package main

import (
	"context"
	"crypto/ed25519"
	"crypto/rand"
	"encoding/json"
	"io"
	"log/slog"
	"net"
	"strings"
	"sync"
	"testing"
	"time"

	"golang.org/x/crypto/ssh"
)

// memSink collects events in memory so tests can inspect them.
type memSink struct {
	mu     sync.Mutex
	events []Event
}

func (m *memSink) Write(e Event) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	m.events = append(m.events, e)
	return nil
}

func (m *memSink) all() []Event {
	m.mu.Lock()
	defer m.mu.Unlock()
	return append([]Event(nil), m.events...)
}

func newTestSigner(t *testing.T) ssh.Signer {
	t.Helper()
	_, priv, err := ed25519.GenerateKey(rand.Reader)
	if err != nil {
		t.Fatal(err)
	}
	signer, err := ssh.NewSignerFromKey(priv)
	if err != nil {
		t.Fatal(err)
	}
	return signer
}

func TestServerRecordsAndRejects(t *testing.T) {
	cfg := Config{
		SensorID:         "test-sensor",
		ServerVersion:    "SSH-2.0-OpenSSH_9.6p1",
		MaxConns:         4,
		HandshakeTimeout: 5 * time.Second,
	}
	sink := &memSink{}
	quiet := slog.New(slog.NewTextHandler(io.Discard, nil))
	srv := NewServer(cfg, newTestSigner(t), sink, quiet)

	ln, err := net.Listen("tcp", "127.0.0.1:0") // port 0 = any free port
	if err != nil {
		t.Fatal(err)
	}
	ctx, cancel := context.WithCancel(context.Background())
	done := make(chan error, 1)
	go func() { done <- srv.Serve(ctx, ln) }()

	clientCfg := &ssh.ClientConfig{
		User:            "root",
		Auth:            []ssh.AuthMethod{ssh.Password("hunter2")},
		HostKeyCallback: ssh.InsecureIgnoreHostKey(), // test only
		Timeout:         5 * time.Second,
	}
	client, err := ssh.Dial("tcp", ln.Addr().String(), clientCfg)
	if err == nil {
		client.Close()
		t.Fatal("login succeeded, but the honeypot must never allow a login")
	}

	cancel()
	if err := <-done; err != nil {
		t.Fatalf("Serve returned %v", err)
	}

	var found bool
	for _, e := range sink.all() {
		if e.Method == "password" && e.Username == "root" && e.Password == "hunter2" {
			found = true
			if e.SrcIP != "127.0.0.1" {
				t.Errorf("src_ip = %q, want 127.0.0.1", e.SrcIP)
			}
			if e.SensorID != "test-sensor" {
				t.Errorf("sensor_id = %q", e.SensorID)
			}
		}
	}
	if !found {
		t.Fatalf("password attempt not recorded, got %+v", sink.all())
	}
}

// The backend depends on these exact field names, so lock them down.
func TestEventJSONShape(t *testing.T) {
	e := Event{
		Time:          time.Date(2026, 12, 8, 10, 0, 0, 0, time.UTC),
		SensorID:      "sg-1",
		SrcIP:         "203.0.113.9",
		SrcPort:       51234,
		Username:      "admin",
		Method:        "password",
		Password:      "123456",
		ClientVersion: "SSH-2.0-libssh_0.9",
	}
	b, err := json.Marshal(e)
	if err != nil {
		t.Fatal(err)
	}
	got := string(b)
	for _, want := range []string{
		`"time":"2026-12-08T10:00:00Z"`,
		`"sensor_id":"sg-1"`,
		`"src_ip":"203.0.113.9"`,
		`"src_port":51234`,
		`"username":"admin"`,
		`"method":"password"`,
		`"password":"123456"`,
	} {
		if !strings.Contains(got, want) {
			t.Errorf("JSON %s is missing %s", got, want)
		}
	}
	if strings.Contains(got, "key_type") {
		t.Errorf("empty key_type should be omitted: %s", got)
	}
}
