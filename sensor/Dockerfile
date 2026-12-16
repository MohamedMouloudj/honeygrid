# syntax=docker/dockerfile:1

# Stage 1: build a static binary. Match the Go version to the "go" line in go.mod.
FROM golang:1.24-alpine AS build
WORKDIR /src
COPY go.mod go.sum ./
RUN go mod download
COPY . .
RUN CGO_ENABLED=0 GOOS=linux go build -trimpath -ldflags="-s -w" -o /out/sensor .
RUN mkdir /out/data

# Stage 2: a tiny image with no shell and no package manager.
FROM gcr.io/distroless/static-debian12:nonroot
COPY --from=build /out/sensor /sensor
COPY --from=build --chown=65532:65532 /out/data /data

# The container listens on 2222 as a non-root user. On the VPS, publish it as
# host port 22 with: -p 22:2222
ENV SENSOR_LISTEN=:2222 \
    SENSOR_HOST_KEY=/data/host_key \
    SENSOR_LOG=/data/events.jsonl

USER 65532:65532
VOLUME ["/data"]
EXPOSE 2222
ENTRYPOINT ["/sensor"]
