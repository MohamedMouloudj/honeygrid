package main

import (
	"encoding/json"
	"io"
	"sync"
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
