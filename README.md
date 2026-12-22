# HoneyGrid

HoneyGrid is a distributed SSH honeypot and event-collection platform. It deploys lightweight Go-based SSH sensors on separate VPS instances, forwards captured login activity to a central backend through RabbitMQ, and provides a Django dashboard and API for reviewing and querying the collected events.

The project was built primarily as a practical engineering exercise: to strengthen hands-on experience with **Go**, **Django**, **Ansible**, Docker-based deployment, message-driven systems, and the collection and processing of security events across distributed hosts.

> **Project status:** This README describes the current repository and deployment design. The Ansible playbook currently prepares the backend tunnel account and firewall access, then configures the sensors and their persistent SSH tunnels. The backend Docker Compose stack is initialized separately on the backend host. Check the current `infra/site.yml` before assuming backend application auto-deployment is included.

## Architecture

HoneyGrid has three main parts:

1. **Sensors:** independent Go SSH honeypots running in Docker on separate VPS instances.
2. **Backend:** RabbitMQ, a Django REST API and dashboard, a RabbitMQ consumer, and PostgreSQL, deployed with Docker Compose.
3. **Infrastructure:** Ansible configures the sensor hosts, authorizes their SSH tunnel keys on the backend, installs persistent systemd tunnel services, manages UFW rules, and builds/runs the sensor containers.

![HoneyGrid architecture](docs/images/honeygrid-architecture.png)

### Event flow

1. An SSH client connects to a sensor's public TCP port `22`.
2. The Go honeypot handles the SSH interaction and records login attempts.
3. Each event is written to the sensor's local JSONL file. When RabbitMQ is configured, the sensor also publishes the event to the `events` exchange and waits for a publisher confirmation.
4. A persistent SSH local-forwarding tunnel carries AMQP traffic from each sensor to the backend's loopback RabbitMQ listener. The broker is not exposed publicly for sensor traffic.
5. The Django consumer reads messages from RabbitMQ, processes and stores events in PostgreSQL, then acknowledges successful messages.
6. The dashboard and REST API expose the stored data to an authenticated operator.

The local JSONL file is a fallback and an additional local record. It is stored in a named Docker volume so it survives sensor-container replacement.

## Repository layout

```text
honeygrid/
├── backend/                 # Django project, API, dashboard and consumer
├── sensor/                  # Go SSH honeypot and Dockerfile
├── infra/                   # Ansible inventory, variables, playbook and templates
├── docker-compose.yml       # Backend services
├── .env.example             # Backend environment template
└── README.md
```

## 1. Sensor: Go SSH honeypot

The sensor is a small SSH service written in Go. It accepts SSH connections, records authentication attempts as structured events, and can publish those events to RabbitMQ.

### Main characteristics

- Go application with configurable listen address, sensor ID, SSH banner, connection limit and handshake timeout.
- Captures SSH login activity and emits structured event records.
- Writes events as JSON Lines (`events.jsonl`).
- Supports a RabbitMQ publishing sink when `AMQP_URL` is configured.
- Uses publisher confirmations and persistent RabbitMQ messages.
- Keeps local JSONL logging enabled even when RabbitMQ publishing is enabled.
- Stores the SSH host key and event log under `/data`.
- Runs as a non-root user in a small distroless Docker image.

### Build and run locally

Requirements: Go version compatible with `sensor/go.mod` and Docker if you want to build the container image.

```bash
cd sensor
go test ./...
go build -o sensor .
```

Build the Docker image from the repository root:

```bash
docker build -t honeygrid-sensor:local ./sensor
```

Run a local sensor on a non-privileged host port:

```bash
docker volume create sensor-data

docker run -d \
  --name honeygrid-sensor \
  --restart unless-stopped \
  -p 2222:2222 \
  -v sensor-data:/data \
  -e SENSOR_ID=sensor-local \
  honeygrid-sensor:local
```

The sensor listens inside the container on port `2222`. In production, the host publishes TCP `22` to the container's `2222`.

### Sensor configuration

| Variable                   | Purpose                                            | Default / example    |
| -------------------------- | -------------------------------------------------- | -------------------- |
| `SENSOR_LISTEN`            | TCP address the honeypot listens on                | `:2222`              |
| `SENSOR_ID`                | Identifier included in captured events             | Hostname             |
| `SENSOR_HOST_KEY`          | SSH host-key file path                             | `host_key`           |
| `SENSOR_LOG`               | JSONL event log path; `-` means stdout             | `-`                  |
| `SENSOR_BANNER`            | SSH server banner presented to clients             | Application default  |
| `SENSOR_MAX_CONNS`         | Maximum concurrent connections                     | `256`                |
| `SENSOR_HANDSHAKE_TIMEOUT` | SSH handshake timeout                              | `30s`                |
| `AMQP_URL`                 | RabbitMQ connection URL; empty disables publishing | Optional             |
| `AMQP_EXCHANGE`            | RabbitMQ exchange                                  | `events`             |
| `AMQP_ROUTING_KEY`         | Routing key for published events                   | `sensor.<sensor-id>` |
| `AMQP_CONFIRM_TIMEOUT`     | Publisher confirmation timeout                     | `5s`                 |

Do not put production RabbitMQ credentials in source files, shell history, or committed configuration. Supply them through the deployment environment.

### Persistent sensor data

The Docker volume mounted at `/data` contains:

- `events.jsonl`: locally captured events.
- `host_key`: the sensor's SSH host key.

Recreating the container while reusing the same named volume preserves both files. Do not remove the volume or use `docker rm -v` when replacing a sensor container.

Example inspection commands:

```bash
docker ps --filter name=sensor
docker logs --tail 50 sensor
docker volume inspect sensor-data
```

The host-side volume path can be found with:

```bash
docker volume inspect sensor-data
```

## 2. Backend: Django, RabbitMQ and PostgreSQL

The backend is a Django 6.1 application with Django REST Framework. It receives events through the HTTP ingest endpoint, the RabbitMQ consumer, or JSONL file imports. These paths share event-cleaning and duplicate-handling logic.

### Services

| Service    | Responsibility                                              |
| ---------- | ----------------------------------------------------------- |
| `web`      | Django application, dashboard, API and schema documentation |
| `consumer` | Consumes RabbitMQ messages and stores events                |
| `rabbitmq` | Durable message broker                                      |
| `db`       | PostgreSQL event storage                                    |

The Compose stack binds the web, AMQP and management ports to `127.0.0.1`. This avoids exposing these services directly on public interfaces. Use a properly configured TLS reverse proxy before exposing the web application externally. I did not use adomain or TLS cert in my implementation.

### Backend environment

Run these commands from the repository root on the backend host:

```bash
cp .env.example .env
chmod 600 .env
```

Edit `.env` and replace every placeholder with a strong, unique value. Generate secrets with:

```bash
python3 -c "import secrets; print(secrets.token_urlsafe(40))"
```

Important variables:

| Variable                                            | Purpose                                                                         |
| --------------------------------------------------- | ------------------------------------------------------------------------------- |
| `DJANGO_SECRET_KEY`                                 | Django signing secret                                                           |
| `DJANGO_DEBUG`                                      | Debug mode; use `0` in production                                               |
| `ALLOWED_HOSTS`                                     | Allowed hostnames                                                               |
| `DJANGO_HTTPS`                                      | Enable HTTPS-related Django hardening when TLS is terminated by a reverse proxy |
| `POSTGRES_DB`, `POSTGRES_USER`, `POSTGRES_PASSWORD` | PostgreSQL database credentials                                                 |
| `RABBITMQ_USER`, `RABBITMQ_PASSWORD`                | Backend RabbitMQ default account used by Compose and the consumer               |
| `SENSOR_API_KEY`                                    | Shared secret for the HTTP ingest endpoint                                      |

`RABBITMQ_USER` and `RABBITMQ_PASSWORD` are required by the current Compose configuration. They configure the backend RabbitMQ account and are used to construct the consumer's AMQP connection URL. They are **not** the separate per-sensor RabbitMQ credentials used by the sensors.

The `.env` file stays on the host in the Compose project directory. Compose reads it and injects the configured values into the relevant containers at runtime. It is not copied into the Docker image.

### Start the backend

```bash
docker compose up -d --build
docker compose ps
```

Create the first Django administrator:

```bash
docker compose exec web python manage.py createsuperuser
```

Check application health:

```bash
curl -i http://127.0.0.1:8000/api/health/
```

Useful local URLs:

| URL                                 | Purpose                                        |
| ----------------------------------- | ---------------------------------------------- |
| `http://127.0.0.1:8000/`            | Dashboard                                      |
| `http://127.0.0.1:8000/admin/`      | Django administration                          |
| `http://127.0.0.1:8000/api/docs/`   | Swagger UI                                     |
| `http://127.0.0.1:8000/api/redoc/`  | ReDoc                                          |
| `http://127.0.0.1:8000/api/schema/` | OpenAPI schema                                 |
| `http://127.0.0.1:15672/`           | RabbitMQ management UI, backend localhost only |

### API overview

| Method and path            | Authentication        | Purpose                                            |
| -------------------------- | --------------------- | -------------------------------------------------- |
| `POST /api/ingest/`        | `X-Sensor-Key`        | Ingest one event or an array of up to 1,000 events |
| `GET /api/events/`         | Session or token      | List and filter events                             |
| `GET /api/events/{id}/`    | Session or token      | Retrieve one event                                 |
| `GET /api/stats/?hours=72` | Session or token      | Aggregated event statistics                        |
| `GET /api/health/`         | None                  | Application and database health                    |
| `POST /api/token/`         | Username and password | Obtain an API token                                |

Example:

```bash
curl -H "Authorization: Token <token>" \
  "http://127.0.0.1:8000/api/stats/"
```

### Import sensor JSONL files

If you have copied a sensor's JSONL file to the backend host, import it from the repository root:

```bash
docker compose run --rm \
  -v "$PWD:/data" \
  web python manage.py import_events /data/sensor1-events.jsonl
```

The importer is safe to run repeatedly because event deduplication is enforced by the event hash.

### Backend data persistence

The Compose file defines two named volumes:

- `pgdata`: PostgreSQL data.
- `rmqdata`: RabbitMQ data.

Normal container recreation and image rebuilds preserve these named volumes. **Never use `docker compose down -v`** if you intend to retain the database and broker state. Back up important data separately before host removal or destructive maintenance.

### Tests

```bash
cd backend
python -m pip install -r requirements.txt
DJANGO_DEBUG=1 python manage.py test
```

When using the repository's `uv` setup:

```bash
cd backend
uv sync
DJANGO_DEBUG=1 uv run python manage.py test
```

## 3. Infrastructure: Ansible deployment

The `infra/` directory contains the Ansible playbook and templates used to prepare the backend for sensor tunnels and configure the sensor VPS instances.

### What Ansible configures

- Creates the dedicated `sensor-tunnel` account on the backend.
- Adds backend UFW rules allowing the sensor public IPs to reach the backend SSH tunnel port.
- Installs required sensor-host packages and verifies Docker availability.
- Detects the Docker bridge subnet and gateway.
- Adds UFW rules for public honeypot SSH, restricted host administration, and container-to-tunnel traffic.
- Generates a unique Ed25519 tunnel key on each sensor and authorizes its public key on the backend.
- Installs an SSH client configuration and a systemd service for each persistent RabbitMQ tunnel.
- Checks out the HoneyGrid repository on each sensor, builds the Go image when required, creates the persistent event volume, and runs the container.

The playbook does not install Docker, enable UFW, manage the provider's cloud firewall, create RabbitMQ sensor accounts, or configure the backend RabbitMQ topology. Those are prerequisites or separate administrative tasks.

### Prerequisites

- One backend Linux VPS and at least two sensor Linux VPS instances.
- SSH administrative access to all hosts.
- Docker Engine and the Docker Compose plugin installed on the backend.
- Docker Engine installed and running on each sensor.
- Git installed by Ansible on sensor hosts.
- Ansible installed on the controller.
- Network/provider firewall rules allowing:
  - Public TCP `22` to each sensor for honeypot traffic.
  - Your administration source to the sensor SSH administration port (the example inventory uses `2222`).
  - Each sensor's public IP to the backend SSH tunnel port (example: `2222`).
- A backend RabbitMQ listener bound to loopback on port `5672`.
- A separate RabbitMQ account for each sensor, with only the permissions needed to publish to the `events` exchange.

Do not expose backend RabbitMQ port `5672` publicly. The sensor tunnels connect to the backend's loopback listener.

### Prepare the Ansible controller

The controller can be Linux or Windows with WSL2. Ansible should run inside a Linux environment, not a Windows Python virtual environment accessed through `/mnt/c` or `/mnt/d`.

#### Linux

Install Python, SSH and `uv` using your distribution's package manager or the official `uv` installation instructions. Then:

```bash
git clone https://github.com/MohamedMouloudj/honeygrid.git
cd honeygrid/infra

uv sync
uv run ansible-galaxy collection install -r requirements.yml
```

If you prefer a standard Python virtual environment and the project does not provide a usable `uv` environment:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install ansible
ansible-galaxy collection install -r requirements.yml
```

#### Windows with WSL2

1. Install WSL2 and a Linux distribution such as Ubuntu.
2. Open the Linux distribution terminal.
3. Install Git, Python and `uv` inside WSL.
4. Clone the repository into the WSL Linux filesystem, for example under `~/work/`, rather than a Windows-mounted `/mnt/c` or `/mnt/d` directory.
5. Follow the Linux commands above.

Example:

```bash
mkdir -p ~/work
cd ~/work
git clone https://github.com/MohamedMouloudj/honeygrid.git
cd honeygrid/infra
uv sync
uv run ansible-galaxy collection install -r requirements.yml
```

Keep the Ansible virtual environment in WSL. A Windows-created `.venv` is not a Linux virtual environment and cannot be activated from WSL.

### Configure SSH access

Ansible uses SSH to connect to the managed hosts. You can use SSH keys with or without passphrases. For encrypted keys, load them into an SSH agent before running Ansible.

Example SSH agent setup on Linux or WSL:

```bash
eval "$(ssh-agent -s)"
ssh-add ~/.ssh/<backend-key>
ssh-add ~/.ssh/<sensor-1-key>
ssh-add ~/.ssh/<sensor-2-key>
```

A generic SSH config can simplify host access:

```sshconfig
Host honeygrid-backend
    HostName <BACKEND_PUBLIC_IP>
    User <ADMIN_USER>
    Port <ADMIN_SSH_PORT>
    IdentityFile ~/.ssh/<BACKEND_KEY>
    IdentitiesOnly yes

Host honeygrid-sensor-1
    HostName <SENSOR_1_PUBLIC_IP>
    User <ADMIN_USER>
    Port <ADMIN_SSH_PORT>
    IdentityFile ~/.ssh/<SENSOR_1_KEY>
    IdentitiesOnly yes

Host honeygrid-sensor-2
    HostName <SENSOR_2_PUBLIC_IP>
    User <ADMIN_USER>
    Port <ADMIN_SSH_PORT>
    IdentityFile ~/.ssh/<SENSOR_2_KEY>
    IdentitiesOnly yes
```

If your `ansible.cfg` sets `ssh_args` to use a specific SSH config, use the actual absolute path to that file. Do not use a literal `~` in a setting that does not expand it.

Test SSH connectivity before running Ansible:

```bash
ssh honeygrid-backend
ssh honeygrid-sensor-1
ssh honeygrid-sensor-2
```

### SSH Port Forwarding

![SSH Tuenneling and Port Forwarding](docs/images/ssh-tunneling.png)

HoneyGrid uses SSH local port forwarding to avoid exposing RabbitMQ and the Django web application directly to the public internet. No public domain or TLS certificate is required for these access paths.

#### Sensor to Backend: RabbitMQ

Each sensor establishes an SSH tunnel to the backend. The sensor's Docker container sends AMQP traffic through the tunnel to the backend's RabbitMQ instance.

Run on each sensor (normally managed by the Ansible systemd service):

```bash
ssh -N \
  -L 172.17.0.1:5673:127.0.0.1:5672 \
  -p 2222 \
  sensor-tunnel@BACKEND_IP
```

- `172.17.0.1:5673`: tunnel endpoint on the sensor's Docker bridge gateway.
- `127.0.0.1:5672`: RabbitMQ listener on the backend.
- The sensor container connects to `host.docker.internal:5673`.
- Backend SSH access is restricted to the sensor public IPs.

Each sensor runs its own tunnel. The same local port can be reused because the sensors are separate machines.

#### Workstation to Backend: Dashboard Access

To access the Django web application without exposing its port publicly, establish a tunnel from your workstation:

```bash
ssh -N -L 8765:127.0.0.1:8000 BACKEND_USER@BACKEND_IP -p BACKEND_SSH_PORT
```

Then open:

```text
http://127.0.0.1:8765
```

The connection is forwarded to `127.0.0.1:8000` on the backend, where the Django application is listening.

Keep the SSH session running while using the dashboard. This provides encrypted transport between your workstation and the backend without requiring a public domain or TLS certificate.

### Configure inventory

Copy the example inventory:

```bash
cd infra
cp inventory.ini.example inventory.ini
```

Edit `inventory.ini` with your own host addresses, SSH users, ports and sensor volume names. Keep the inventory aliases consistent with the host/group names referenced in `site.yml`.

Example structure:

```ini
[backend]
backend ansible_host=<BACKEND_PUBLIC_IP> ansible_user=<ADMIN_USER> ansible_port=<ADMIN_SSH_PORT>

[sensors]
sensor-1 ansible_host=<SENSOR_1_PUBLIC_IP> ansible_user=<ADMIN_USER> ansible_port=<ADMIN_SSH_PORT> sensor_id=sensor-1 sensor_data_volume=sensor-data
sensor-2 ansible_host=<SENSOR_2_PUBLIC_IP> ansible_user=<ADMIN_USER> ansible_port=<ADMIN_SSH_PORT> sensor_id=sensor-2 sensor_data_volume=sensor-data

[all:vars]
ansible_python_interpreter=/usr/bin/python3
```

The example playbook expects the backend inventory alias `backend` and sensor group `sensors`. If you change those names, update the corresponding variables and references in the playbook.

### Configure Ansible variables and secrets

Review the variables in `group_vars/` and set the backend SSH address, port, tunnel user, repository URL, sensor image/container settings, tunnel port, and administrator source CIDR.

Set the administrator CIDR to the public IP address from which you administer the sensor hosts, in CIDR notation. For a single IPv4 address, use `/32`. Do not leave a placeholder value.

Store the per-sensor RabbitMQ credentials in an Ansible Vault file. The repository may provide an example file; copy it to the path expected by the current `group_vars` layout, fill in unique credentials, and encrypt it:

```bash
ansible-vault encrypt group_vars/<vault-file>
```

If starting from a plaintext vault file, ensure it is ignored by Git before adding real credentials. Do not commit the inventory, vault secrets, private keys, or `.env` files.

The passwords are URL-encoded when Ansible builds each sensor's `AMQP_URL`.

### RabbitMQ sensor accounts

Create a distinct publish-only RabbitMQ account for each sensor on the backend. The account names and passwords must match the Ansible Vault variables.

The current Ansible playbook expects these accounts to exist already. It does not create them or modify broker permissions. Grant only the permissions required to publish to the `events` exchange, and avoid granting management or broad configure/read permissions.

The Django consumer and the sensors use different RabbitMQ credentials:

- Backend `RABBITMQ_USER` / `RABBITMQ_PASSWORD`: backend broker account used by the consumer.
- Per-sensor accounts: separate credentials supplied to the Go sensors by Ansible Vault.

### Run and validate Ansible

From the `infra/` directory:

```bash
uv run ansible all -m ping
uv run ansible-inventory --graph
uv run ansible-playbook site.yml --syntax-check
```

Run the full deployment:

```bash
uv run ansible-playbook site.yml --ask-vault-pass
```

To configure one sensor at a time, include the backend in the limit so delegated key-authorization tasks can reach it:

```bash
uv run ansible-playbook site.yml --limit 'backend,sensor-1' --ask-vault-pass
uv run ansible-playbook site.yml --limit 'backend,sensor-2' --ask-vault-pass
```

Use the inventory aliases exactly as defined in your `inventory.ini`.

### Persistent tunnel verification

On each sensor:

```bash
sudo systemctl status honeygrid-tunnel
sudo systemctl is-enabled honeygrid-tunnel
sudo ss -lntp | grep 5673
```

The tunnel service is configured to restart after failures and start after reboot. It forwards a sensor-local port on the Docker bridge gateway to the backend's loopback RabbitMQ port.

Test connectivity from a Docker bridge container:

```bash
docker run --rm --network bridge busybox nc -vz -w 5 host.docker.internal 5673
```

Check the sensor container and events:

```bash
docker ps --filter name=sensor
docker logs --tail 50 sensor
docker volume inspect sensor-data
```

The actual named volume may differ per sensor. Use the value configured in that sensor's inventory entry.

### Testing the SSH Honeypot

HoneyGrid is deployed on public VPS instances and continuously collects real SSH connection attempts originating from the public internet. The collected events are not simulated.

For a controlled test, connect to a sensor you own using an intentionally invalid username:

```bash
ssh -p 22 test-user@SENSOR_PUBLIC_IP
```

Enter an incorrect password if prompted. Then inspect the sensor's local event log:

```bash
docker exec sensor tail -f /data/events.jsonl
```

You can also check the dashboard for the corresponding event, using your test workstation's public IP and the test timestamp to identify it.

Only run tests against your own HoneyGrid sensors or systems for which you have explicit authorization.

### What a normal deployment changes

Ansible is designed to be idempotent: repeated runs should leave already-correct resources unchanged. A sensor source update can trigger an image rebuild and container replacement. The existing named event volume is reused, preserving `events.jsonl` and the sensor SSH host key.

The playbook's backend tasks prepare the tunnel account and UFW access. Backend application updates are performed with Docker Compose from the backend repository directory. To rebuild and update the application services manually:

```bash
cd <BACKEND_REPOSITORY_DIRECTORY>
docker compose up -d --build web consumer
```

Use the same Compose project directory as the existing deployment. Do not run `docker compose down -v`; that would remove the named volumes.

## Screenshots and deployment evidence

### Dashboard

![HoneyGrid dashboard](docs/images/dashboard.png)

### Ansible deployment

![Ansible deployment recap](docs/images/ansible-recap.png)

### My Deployments on Vultr

![Vultr instances](docs\images\instances.png)

![Vultr sensor1 firewall group](docs\images\fwg-sensor1.png)

![Vultr sensor2 firewall group](docs\images\fwg-sensor2.png)

![Vultr backend firewall group](docs\images\fwg-backend.png)

### Exported Data

[PG DB Dump](https://drive.google.com/drive/folders/1oniup_5_XmhzsfxeL2yMsioEdzdmznlo?usp=sharing)

[Authentication Attempts Event Logs](https://drive.google.com/drive/folders/10G9l6F87lW4fzySg_q6Rlqnbjr0iNOdg?usp=sharing)

## Security and operational notes

- HoneyGrid is a honeypot. Deploy it only on infrastructure you own or are authorized to operate.
- Treat captured usernames, passwords and source IP addresses as sensitive data.
- Restrict access to the dashboard, API, RabbitMQ management UI and backend administration ports.
- Keep `.env`, Ansible Vault files, SSH private keys and captured event files out of Git.
- Use unique credentials for the Django secret, PostgreSQL, backend RabbitMQ and each sensor RabbitMQ account.
- The current Compose ports bind to loopback. Configure a TLS reverse proxy and trusted host/CSRF settings before exposing the dashboard.
- The SSH tunnel protects the sensor-to-backend AMQP path in transit, listening on port `5672` on backend and forwarding to `5673` on sensors by Docker containers. The current architecture does not yet implement direct RabbitMQ TLS on port `5671`.
- Back up PostgreSQL and RabbitMQ data before deleting or rebuilding VPS instances.

## Shutting down and removing infrastructure

VPS instances incur cost while they exist. Before deleting them, decide whether you need to retain captured events or application data.
For my case, I decided to delete VPS instances and I copied events and db using `scp` to my workstation.

### Preserve data before deleting a sensor

On each sensor, copy the JSONL file from the named volume to a safe location:

```bash
docker run --rm \
  -v sensor-data:/data \
  -v "$PWD:/backup" \
  alpine \
  cp /data/events.jsonl /backup/sensor-events.jsonl
```

Replace `sensor-data` with the actual volume name for that sensor. You can then import the copied file into another backend using the importer described above.

### Preserve backend data

Back up PostgreSQL and, if required, RabbitMQ data before deleting the backend VPS. For example, create a logical PostgreSQL dump:

```bash
docker compose exec -T db sh -c \
  'pg_dump -U "$POSTGRES_USER" "$POSTGRES_DB"' > honeygrid-postgres.sql
```

Run the command from a shell where the variables are available, or provide the database/user values explicitly. Store backups securely and verify that they can be restored.

### Stop services

To stop backend containers without deleting volumes:

```bash
docker compose stop
```

To stop a sensor container without deleting its volume:

```bash
docker stop sensor
```

To stop a sensor tunnel:

```bash
sudo systemctl disable --now honeygrid-tunnel
```

Only delete VPS instances after confirming that required data and screenshots have been backed up. Deleting a VPS also deletes its local Docker volumes unless those volumes have been backed up elsewhere.

## License

Add the project's chosen license here. If no license file is present, the repository is not yet explicitly licensed for reuse.
