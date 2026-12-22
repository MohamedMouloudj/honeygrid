package main

import (
	"os"
	"strconv"
	"time"
)

// Settings come from environment variables
type Config struct {
	ListenAddr         string        // where to listen, e.g. ":2222"
	SensorID           string        // name stamped on every event
	HostKeyPath        string        // SSH host key file, created if missing
	LogPath            string        // events file, or "-" for stdout
	ServerVersion      string        // the fake SSH banner shown to scanners
	MaxConns           int           // simultaneous connections we will serve
	HandshakeTimeout   time.Duration // how long a client may take to give up
	AMQPURL            string
	AMQPExchange       string
	AMQPRoutingKey     string
	AMQPConfirmTimeout time.Duration
}

func LoadConfig() Config {
	hostname, _ := os.Hostname()
	sensorID := env("SENSOR_ID", hostname)
	return Config{
		ListenAddr:  env("SENSOR_LISTEN", ":2222"),
		SensorID:    env("SENSOR_ID", hostname),
		HostKeyPath: env("SENSOR_HOST_KEY", "host_key"),
		LogPath:     env("SENSOR_LOG", "-"),
		// Matches the banner of a stock Ubuntu 24.04 OpenSSH server.
		ServerVersion:    env("SENSOR_BANNER", "SSH-2.0-OpenSSH_9.6p1 Ubuntu-3ubuntu13.5"),
		MaxConns:         envInt("SENSOR_MAX_CONNS", 256),
		HandshakeTimeout: envDuration("SENSOR_HANDSHAKE_TIMEOUT", 30*time.Second),

		AMQPURL:            env("AMQP_URL", ""),
		AMQPExchange:       env("AMQP_EXCHANGE", "events"),
		AMQPRoutingKey:     env("AMQP_ROUTING_KEY", "sensor."+sensorID),
		AMQPConfirmTimeout: envDuration("AMQP_CONFIRM_TIMEOUT", 5*time.Second),
	}
}

// env returns the variable's value, or def when it is unset or empty.
func env(key, def string) string {
	if v := os.Getenv(key); v != "" {
		return v
	}
	return def
}

// envInt converts and return the variable's int value, or def when it is unset or empty.
func envInt(key string, def int) int {
	if v := os.Getenv(key); v != "" {
		if n, err := strconv.Atoi(v); err == nil && n > 0 {
			return n
		}
	}
	return def
}

// envDuration converts and return the durration value, or def when it is unset or empty.
func envDuration(key string, def time.Duration) time.Duration {
	if v := os.Getenv(key); v != "" {
		if d, err := time.ParseDuration(v); err == nil && d > 0 {
			return d
		}
	}
	return def
}
