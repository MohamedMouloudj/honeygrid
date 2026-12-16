package main

import (
	"context"
	"errors"
	"log/slog"
	"net"
	"sync"
	"time"

	"golang.org/x/crypto/ssh"
)

// errDenied is returned from every auth callback. Returning an error tells the
// SSH library "this attempt failed", so NO login can ever succeed. This is the
// whole safety property of the honeypot: it never gives anyone a shell.
var errDenied = errors.New("permission denied")

type Server struct {
	cfg    Config
	sink   Sink
	log    *slog.Logger
	sshCfg *ssh.ServerConfig
	sem    chan struct{} // counting semaphore: one slot per live connection
	wg     sync.WaitGroup
}

func NewServer(cfg Config, signer ssh.Signer, sink Sink, log *slog.Logger) *Server {
	s := &Server{
		cfg:  cfg,
		sink: sink,
		log:  log,
		sem:  make(chan struct{}, cfg.MaxConns),
	}
	s.sshCfg = &ssh.ServerConfig{
		ServerVersion:     cfg.ServerVersion,
		PasswordCallback:  s.onPassword,
		PublicKeyCallback: s.onPublicKey,
	}
	s.sshCfg.AddHostKey(signer)
	return s
}

// Serve accepts connections until ctx is cancelled, then waits for the
// in-flight ones to finish.
func (s *Server) Serve(ctx context.Context, ln net.Listener) error {
	// Closing the listener is how we unblock Accept when shutting down.
	go func() {
		<-ctx.Done()
		ln.Close()
	}()

	for {
		conn, err := ln.Accept()
		if err != nil {
			if ctx.Err() != nil {
				s.wg.Wait()
				return nil
			}
			s.log.Error("accept failed", "err", err)
			time.Sleep(100 * time.Millisecond) // avoid a hot loop on errors
			continue
		}

		// Non-blocking acquire: if all slots are taken, drop the connection
		// instead of letting a flood exhaust memory.
		select {
		case s.sem <- struct{}{}:
		default:
			conn.Close()
			continue
		}

		s.wg.Add(1)
		go func() {
			defer s.wg.Done()
			defer func() { <-s.sem }() // release the slot
			s.handle(conn)
		}()
	}
}

func (s *Server) handle(conn net.Conn) {
	defer conn.Close()

	// One deadline covers the whole exchange, so slow or silent clients
	// cannot hold a slot forever.
	conn.SetDeadline(time.Now().Add(s.cfg.HandshakeTimeout))

	// Runs the SSH handshake and authentication. It calls our callbacks for
	// each attempt, and since they always reject, it returns an error.
	sconn, _, _, err := ssh.NewServerConn(conn, s.sshCfg)
	if err != nil {
		s.log.Debug("session ended", "remote", conn.RemoteAddr().String(), "err", err)
		return
	}
	// Unreachable while the callbacks reject everything. Close defensively
	// so a future bug can never leave an open session.
	sconn.Close()
}

func (s *Server) onPassword(c ssh.ConnMetadata, pw []byte) (*ssh.Permissions, error) {
	s.record(c, "password", truncate(string(pw), 256), nil)
	return nil, errDenied
}

func (s *Server) onPublicKey(c ssh.ConnMetadata, key ssh.PublicKey) (*ssh.Permissions, error) {
	s.record(c, "publickey", "", key)
	return nil, errDenied
}

func (s *Server) record(c ssh.ConnMetadata, method, password string, key ssh.PublicKey) {
	ev := Event{
		Time:          time.Now().UTC(),
		SensorID:      s.cfg.SensorID,
		Username:      truncate(c.User(), 128),
		Method:        method,
		Password:      password,
		ClientVersion: truncate(string(c.ClientVersion()), 128),
	}
	// Type assertion: RemoteAddr() returns the net.Addr interface, and for
	// TCP the concrete type is *net.TCPAddr, which has IP and Port.
	if addr, ok := c.RemoteAddr().(*net.TCPAddr); ok {
		ev.SrcIP = addr.IP.String()
		ev.SrcPort = addr.Port
	}
	if key != nil {
		ev.KeyType = key.Type()
		ev.KeyFingerprint = ssh.FingerprintSHA256(key)
	}
	if err := s.sink.Write(ev); err != nil {
		s.log.Error("could not write event", "err", err)
	}
}

// truncate caps attacker-controlled strings so one huge input cannot bloat
// the logs.
func truncate(s string, n int) string {
	if len(s) <= n {
		return s
	}
	return s[:n]
}
