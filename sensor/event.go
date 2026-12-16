package main

import "time"

// Event is one login attempt captured by the sensor. It is the contract with
// the backend: the Django consumer reads exactly these JSON field names.
//
type Event struct {
	Time           time.Time `json:"time"`
	SensorID       string    `json:"sensor_id"`
	SrcIP          string    `json:"src_ip"`
	SrcPort        int       `json:"src_port"`
	Username       string    `json:"username"`
	Method         string    `json:"method"` // "password" or "publickey"
	Password       string    `json:"password,omitempty"`
	KeyType        string    `json:"key_type,omitempty"`
	KeyFingerprint string    `json:"key_fingerprint,omitempty"`
	ClientVersion  string    `json:"client_version"`
}
