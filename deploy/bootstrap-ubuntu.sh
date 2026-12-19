#!/usr/bin/env bash
# Run on your new dedicated Ubuntu 24.04 x86_64 Lightsail server, not Windows.
set -euo pipefail
. /etc/os-release
[[ "$ID" == ubuntu && "${VERSION_ID:-}" == 24.04 && "$(uname -m)" == x86_64 ]] || {
  echo "This bootstrap targets Ubuntu 24.04 x86_64 only."; exit 1;
}
sudo apt-get update
sudo apt-get install -y ca-certificates curl git python3 nano
sudo install -m 0755 -d /etc/apt/keyrings
sudo curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
sudo chmod a+r /etc/apt/keyrings/docker.asc
sudo tee /etc/apt/sources.list.d/docker.sources >/dev/null <<SOURCE
Types: deb
URIs: https://download.docker.com/linux/ubuntu
Suites: ${UBUNTU_CODENAME:-$VERSION_CODENAME}
Components: stable
Architectures: $(dpkg --print-architecture)
Signed-By: /etc/apt/keyrings/docker.asc
SOURCE
sudo apt-get update
sudo apt-get install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
sudo systemctl enable --now docker
sudo docker version
sudo docker compose version

# Optional 4 GiB swap to cushion build/model peaks on 4 GiB RAM.
# Never modify existing swap or overwrite an existing /swapfile.
if [[ -z "$(swapon --show=NAME --noheadings)" ]]; then
  if sudo test -e /swapfile; then
    echo "Existing /swapfile found; inspect manually, not overwriting it."
  elif [[ "$(df --output=avail -B1 / | tail -1 | tr -d ' ')" -ge 10737418240 ]]; then
    sudo install -m 600 /dev/null /swapfile
    sudo dd if=/dev/zero of=/swapfile bs=1M count=4096 status=progress
    sudo mkswap /swapfile
    sudo swapon /swapfile
    if ! grep -Eq '^/swapfile[[:space:]]' /etc/fstab; then
      echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab >/dev/null
    fi
  else
    echo "Not enough free disk for swap. Inspect disk space before proceeding."
  fi
fi
free -h
df -h /
