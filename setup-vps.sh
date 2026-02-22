#!/usr/bin/env bash
# setup-vps.sh — One-shot provisioning for a fresh Ubuntu 22.04 EC2 instance.
#
# Run this ONCE as the default ubuntu user (which has sudo):
#   bash setup-vps.sh
#
# What it does:
#   1. Updates the system and installs Python 3.11 + git
#   2. Creates a dedicated 'antidote' system user
#   3. Enables systemd linger so the user service starts at boot
#   4. Clones the repo to /opt/antidote
#   5. Hardens SSH (key-only auth, no root login)
#   6. Sets up UFW firewall (SSH only inbound, all outbound)
#   7. Enables automatic security updates
#   8. Prints next steps

set -euo pipefail

REPO_URL="https://github.com/earlyaidopters/antidote"
INSTALL_DIR="/opt/antidote"
SERVICE_USER="antidote"

# ── Colours ──────────────────────────────────────────────────────────────────
GREEN="\033[0;32m"
YELLOW="\033[1;33m"
RED="\033[0;31m"
RESET="\033[0m"

info()  { echo -e "${GREEN}[✓]${RESET} $*"; }
warn()  { echo -e "${YELLOW}[!]${RESET} $*"; }
fatal() { echo -e "${RED}[✗]${RESET} $*"; exit 1; }

# ── Preflight ────────────────────────────────────────────────────────────────
[[ "$(uname -s)" == "Linux" ]] || fatal "This script is for Linux only."
[[ "$EUID" -ne 0 ]] || fatal "Run as a normal user with sudo, not as root."
command -v sudo >/dev/null || fatal "sudo is required."

echo ""
echo "  ╔══════════════════════════════════════╗"
echo "  ║       Antidote VPS Setup             ║"
echo "  ║   Ubuntu 22.04 · Amazon EC2          ║"
echo "  ╚══════════════════════════════════════╝"
echo ""

# ── 1. System update ─────────────────────────────────────────────────────────
info "Updating system packages..."
sudo apt-get update -qq
sudo DEBIAN_FRONTEND=noninteractive apt-get upgrade -y -qq

# ── 2. Install dependencies ──────────────────────────────────────────────────
info "Installing Python 3.11, venv, and git..."
sudo apt-get install -y -qq python3.11 python3.11-venv python3-pip git

python3.11 --version | grep -q "3.11" || fatal "Python 3.11 installation failed."
info "Python $(python3.11 --version)"

# ── 3. Create dedicated service user ────────────────────────────────────────
if id "$SERVICE_USER" &>/dev/null; then
    warn "User '$SERVICE_USER' already exists — skipping creation."
else
    sudo useradd \
        --system \
        --create-home \
        --home-dir "/home/$SERVICE_USER" \
        --shell /bin/bash \
        --comment "Antidote AI agent" \
        "$SERVICE_USER"
    info "Created user: $SERVICE_USER"
fi

# ── 4. Enable systemd linger (user services survive logout, start at boot) ───
sudo loginctl enable-linger "$SERVICE_USER"
info "Systemd linger enabled for $SERVICE_USER"

# ── 5. Clone / update repo ───────────────────────────────────────────────────
if [ -d "$INSTALL_DIR/.git" ]; then
    warn "Repo already exists at $INSTALL_DIR — pulling latest..."
    sudo git -C "$INSTALL_DIR" pull --ff-only
else
    info "Cloning Antidote to $INSTALL_DIR..."
    sudo git clone "$REPO_URL" "$INSTALL_DIR"
fi

sudo chown -R "$SERVICE_USER:$SERVICE_USER" "$INSTALL_DIR"
sudo chmod 750 "$INSTALL_DIR"
info "Repo ready at $INSTALL_DIR"

# ── 6. Harden SSH ───────────────────────────────────────────────────────────
SSHD_CFG="/etc/ssh/sshd_config"

_set_sshd() {
    local key="$1" val="$2"
    if grep -qE "^#?${key}" "$SSHD_CFG"; then
        sudo sed -i "s|^#\?${key}.*|${key} ${val}|" "$SSHD_CFG"
    else
        echo "${key} ${val}" | sudo tee -a "$SSHD_CFG" >/dev/null
    fi
}

_set_sshd "PermitRootLogin"          "no"
_set_sshd "PasswordAuthentication"   "no"
_set_sshd "PubkeyAuthentication"     "yes"
_set_sshd "MaxAuthTries"             "3"
_set_sshd "LoginGraceTime"           "20"

sudo sshd -t 2>/dev/null && sudo systemctl reload sshd
info "SSH hardened: key-only auth, root login disabled"

# ── 7. UFW firewall ──────────────────────────────────────────────────────────
if command -v ufw &>/dev/null; then
    sudo ufw --force reset >/dev/null
    sudo ufw default deny incoming >/dev/null
    sudo ufw default allow outgoing >/dev/null
    sudo ufw allow 22/tcp comment "SSH" >/dev/null
    sudo ufw --force enable >/dev/null
    info "UFW enabled: inbound SSH only, all outbound allowed"
else
    warn "ufw not found — install it manually: sudo apt-get install ufw"
fi

# ── 8. Automatic security updates ───────────────────────────────────────────
sudo apt-get install -y -qq unattended-upgrades
echo 'Unattended-Upgrade::Automatic-Reboot "false";' \
    | sudo tee /etc/apt/apt.conf.d/51antidote-no-reboot >/dev/null
sudo systemctl enable --now unattended-upgrades >/dev/null 2>&1 || true
info "Automatic security updates enabled"

# ── Done — print next steps ──────────────────────────────────────────────────
echo ""
echo "  ════════════════════════════════════════════"
echo "  Provisioning complete. Next steps:"
echo ""
echo "  1. Switch to the antidote user:"
echo "       sudo -u $SERVICE_USER -i"
echo ""
echo "  2. Run the setup wizard:"
echo "       cd $INSTALL_DIR && ./start.sh"
echo ""
echo "  3. At 'Install auto-start?' → answer Yes"
echo "     (the wizard installs the systemd service)"
echo ""
echo "  4. After the wizard finishes, back up your key:"
echo "       cat ~/.antidote/.keyfile"
echo "     → Save that value in your password manager."
echo ""
echo "  5. Check the service is running:"
echo "       systemctl --user status antidote.service"
echo ""
echo "  6. Harden the antidote user shell (optional):"
echo "       exit   # back to ubuntu user"
echo "       sudo usermod --shell /usr/sbin/nologin $SERVICE_USER"
echo ""
echo "  7. Expand the shell command blocklist in:"
echo "       ~/.antidote/config.json → safety.blocked_commands"
echo "     Recommended additions for Linux:"
echo "       ':(){ :|:& };:', 'chmod -R 777 /', 'passwd', 'sudo',"
echo "       'su -', 'systemctl stop', 'iptables', 'ufw',"
echo "       'curl | bash', 'wget.*| bash', 'bash <(', 'eval ',"
echo "       '/etc/shadow', 'authorized_keys'"
echo "  ════════════════════════════════════════════"
echo ""
