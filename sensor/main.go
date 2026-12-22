package main

import (
	"context"
	"io"
	"log/slog"
	"net"
	"os"
	"os/signal"
	"syscall"
)

func main() {
	if err := run(); err != nil {
		slog.Error("sensor stopped", "err", err)
		os.Exit(1)
	}
}

// run holds the real work and returns an error. Keeping main this small lets
// deferred cleanup (closing files) run before the process exits.
func run() error {
	cfg := LoadConfig()
	// Application logs go to stderr; captured events go to the sink. Keeping
	// them apart means the event file contains only clean JSON lines.
	log := slog.New(slog.NewTextHandler(os.Stderr, nil))

	signer, err := LoadOrCreateHostKey(cfg.HostKeyPath)
	if err != nil {
		return err
	}

	var out io.Writer = os.Stdout
	if cfg.LogPath != "-" {
		f, err := os.OpenFile(cfg.LogPath, os.O_CREATE|os.O_WRONLY|os.O_APPEND, 0o640)
		if err != nil {
			return err
		}
		defer f.Close()
		out = f
	}

	// Local JSONL is always enabled as a fallback.
	sinks := MultiSink{
		NewJSONLSink(out),
	}

	// RabbitMQ publishing is enabled when AMQP_URL is configured.
	if cfg.AMQPURL != "" {
		rabbit := NewRabbitMQSink(
			cfg.AMQPURL,
			cfg.AMQPExchange,
			cfg.AMQPRoutingKey,
			cfg.AMQPConfirmTimeout,
			log,
		)
		defer rabbit.Close()

		sinks = append(sinks, rabbit)
		log.Info("RabbitMQ publishing enabled",
			"exchange", cfg.AMQPExchange,
			"routing_key", cfg.AMQPRoutingKey,
		)
	} else {
		log.Info("RabbitMQ publishing disabled; using local JSONL only")
	}

	srv := NewServer(cfg, signer, sinks, log)

	ln, err := net.Listen("tcp", cfg.ListenAddr)
	if err != nil {
		return err
	}

	// ctx is cancelled on Ctrl+C or when Docker sends SIGTERM (docker stop).
	ctx, stop := signal.NotifyContext(context.Background(), os.Interrupt, syscall.SIGTERM)
	defer stop()

	log.Info("sensor listening", "addr", cfg.ListenAddr, "id", cfg.SensorID,
		"host_key", signer.PublicKey().Type())
	return srv.Serve(ctx, ln)
}
