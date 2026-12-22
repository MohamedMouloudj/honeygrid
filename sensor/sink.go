package main

import (
	"context"
	"encoding/json"
	"errors"
	"io"
	"log/slog"
	"sync"
	"time"

	amqp "github.com/rabbitmq/amqp091-go"
)

// Sink is anything that can receive events. The server only knows this
// interface, so tomorrow's RabbitMQ publisher can be added without touching
// the server code. In Go, a type satisfies an interface just by having the
// methods; there is no "implements" keyword.
type Sink interface {
	Write(Event) error
}

// JSONLSink writes one JSON object per line ("JSON lines"). Many goroutines
// call Write at once, so a mutex keeps each line from interleaving with
// another.
type JSONLSink struct {
	mu  sync.Mutex
	enc *json.Encoder
}

func NewJSONLSink(w io.Writer) *JSONLSink {
	return &JSONLSink{enc: json.NewEncoder(w)}
}

// Encodes the event followed by a newline.
func (s *JSONLSink) Write(e Event) error {
	s.mu.Lock()
	defer s.mu.Unlock()
	return s.enc.Encode(e)
}

// RabbitMQSink publishes events and waits for broker confirmations.
type RabbitMQSink struct {
	mu         sync.Mutex
	url        string
	exchange   string
	routingKey string
	timeout    time.Duration
	conn       *amqp.Connection
	ch         *amqp.Channel
	confirms   <-chan amqp.Confirmation
	log        *slog.Logger
}

func NewRabbitMQSink(url, exchange, routingKey string, timeout time.Duration, log *slog.Logger) *RabbitMQSink {
	return &RabbitMQSink{
		url:        url,
		exchange:   exchange,
		routingKey: routingKey,
		timeout:    timeout,
		log:        log,
	}
}

// connect establishes a connection and enables publisher confirmations.
func (s *RabbitMQSink) connect() error {
	if s.conn != nil && !s.conn.IsClosed() && s.ch != nil && !s.ch.IsClosed() {
		return nil
	}

	s.closeConnection()

	conn, err := amqp.Dial(s.url)
	if err != nil {
		return err
	}

	ch, err := conn.Channel()
	if err != nil {
		conn.Close()
		return err
	}

	if err := ch.Confirm(false); err != nil {
		ch.Close()
		conn.Close()
		return err
	}

	s.conn = conn
	s.ch = ch
	s.confirms = ch.NotifyPublish(make(chan amqp.Confirmation, 1))

	s.log.Info("connected to RabbitMQ", "exchange", s.exchange)
	return nil
}

// Write publishes one persistent message and waits for its confirmation.
func (s *RabbitMQSink) Write(e Event) error {
	s.mu.Lock()
	defer s.mu.Unlock()

	if err := s.connect(); err != nil {
		s.log.Warn("RabbitMQ unavailable - event remains in local JSONL", "err", err)
		return err
	}

	body, err := json.Marshal(e)
	if err != nil {
		return err
	}

	ctx, cancel := context.WithTimeout(context.Background(), s.timeout)
	defer cancel()

	err = s.ch.PublishWithContext(
		ctx,
		s.exchange,
		s.routingKey,
		false,
		false,
		amqp.Publishing{
			ContentType:  "application/json",
			DeliveryMode: amqp.Persistent,
			Timestamp:    e.Time,
			Body:         body,
		},
	)
	if err != nil {
		s.closeConnection()
		s.log.Warn("RabbitMQ publish failed - event remains in local JSONL", "err", err)
		return err
	}

	select {
	case confirmation, ok := <-s.confirms:
		if !ok {
			s.closeConnection()
			return errors.New("RabbitMQ confirmation channel closed")
		}

		if !confirmation.Ack {
			return errors.New("RabbitMQ rejected the published message")
		}

		return nil

	case <-ctx.Done():
		s.closeConnection()
		return errors.New("timed out waiting for RabbitMQ publisher confirmation")
	}
}

func (s *RabbitMQSink) closeConnection() {
	if s.ch != nil {
		_ = s.ch.Close()
		s.ch = nil
	}

	if s.conn != nil {
		_ = s.conn.Close()
		s.conn = nil
	}

	s.confirms = nil
}

func (s *RabbitMQSink) Close() {
	s.mu.Lock()
	defer s.mu.Unlock()
	s.closeConnection()
}

// MultiSink fans one event out to several sinks, for example a local file
// and a message broker.
type MultiSink []Sink

func (m MultiSink) Write(e Event) error {
	var first error
	for _, s := range m {
		if err := s.Write(e); err != nil && first == nil {
			first = err
		}
	}
	return first
}
