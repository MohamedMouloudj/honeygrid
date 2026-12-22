# HoneyGrid Ansible infrastructure

This directory automates the two sensor VPS deployments and their persistent
SSH tunnels to the backend RabbitMQ listener.

## What it does

- Keeps a separate sensor ID, RabbitMQ identity and persistent Docker volume per sensor.
- Creates a unique Ed25519 tunnel key on each sensor and authorizes it on the backend.
- Creates a systemd service for each SSH tunnel, so it reconnects after disconnects and host reboots.
- Detects the Docker bridge subnet and gateway instead of assuming `172.17.0.1`.
- Adds the required UFW allow rules without resetting or enabling UFW.
- Checks out the repository, builds the sensor image when the checkout changes, and runs the container.
- Preserves the named event volume when the container is recreated.

It does **not** manage the Vultr Cloud Firewall, create RabbitMQ users, change backend
RabbitMQ configuration, or enable UFW. Those are deliberately kept separate because
they depend on provider-side rules and the existing backend stack.

## 1. Prepare the Ansible controller

Run these commands from the repository root on your Ansible controller:

```bash
cd infra
cp inventory.ini.example inventory.ini
python3 -m venv .venv
source .venv/bin/activate
pip install ansible
ansible-galaxy collection install -r requirements.yml
```

The controller needs SSH access to the backend and both sensors. The example
inventory uses the current VPS addresses and SSH port `2222`; adjust the SSH
user, key/agent and addresses if your current access details differ.

## 2. Configure secrets

Create the vault file:

```bash
cp group_vars/vault.example.yml group_vars/vault.yml
```

Replace the two RabbitMQ passwords with the actual passwords for `sensor1`
and `sensor2`, then encrypt the file:

```bash
ansible-vault encrypt group_vars/vault.yml
```

Do not commit `vault.yml` or `inventory.ini`. Add both to `.gitignore` if they
are not already ignored.

The passwords are URL-encoded by Ansible when constructing `AMQP_URL`.

## 3. Check connectivity and syntax

```bash
ansible all -m ping
ansible-playbook site.yml --syntax-check
```

The playbook uses `become` and expects administrative privileges on all three
hosts. It also expects Docker to already be installed and running on each
sensor. It intentionally does not install or upgrade Docker.

## 4. Run one sensor at a time

Start with sensor 1:

```bash
ansible-playbook site.yml --limit sensor-1 --ask-vault-pass
```

Then sensor 2:

```bash
ansible-playbook site.yml --limit sensor-2 --ask-vault-pass
```

Or configure both:

```bash
ansible-playbook site.yml --ask-vault-pass
```

The backend preparation play runs only when `backend` is in the play limit.
When using `--limit sensor-1`, the backend is still reached through delegated
tasks for key authorization. If your Ansible version excludes delegated hosts
under `--limit`, run the full playbook or use `--limit 'backend,sensor-1'`.

## 5. Validate

On a sensor:

```bash
systemctl status honeygrid-tunnel
ss -lntp | grep 5673
docker ps --filter name=sensor
docker logs --tail 50 sensor
tail -f /var/lib/docker/volumes/sensor-data/_data/events.jsonl
```

From inside the sensor host, container-to-tunnel connectivity can be tested with:

```bash
docker run --rm --network bridge busybox nc -vz -w 5 host.docker.internal 5673
```

The tunnel listens on the Docker bridge gateway address, not on the public
interface. RabbitMQ remains bound to backend loopback.

## Important deployment notes

1. **Verify the existing data volume name on each sensor before the first run.**
   The example uses `sensor-data` on both hosts. If sensor 2 uses another volume,
   change `sensor_data_volume` on its inventory line. Never remove the old volume.
2. **Vultr Cloud Firewall remains separate.** Backend TCP `2222` must allow the
   sensor public IPs. Sensor TCP `22` must remain open for honeypot traffic, and
   sensor TCP `2222` must remain open for your administration source.
3. **RabbitMQ users must already exist.** The playbook expects `sensor1` and
   `sensor2` with write permission to `events` and no broader permissions.
4. The playbook adds host UFW rules but does not enable UFW or alter default
   policies. Review the resulting rules before changing firewall policy.
5. The image is built on each sensor from the checked-out `main` branch. Ensure
   the RabbitMQ publisher changes are committed and pushed before running this.
6. The container publishes host port `22` to container port `2222`. Host
   administration remains on port `2222`.

## Files not to commit

```gitignore
inventory.ini
group_vars/vault.yml
.venv/
```
