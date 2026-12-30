#!/bin/bash

# stop on the first error : goad does not launch the playbooks if this script fails
set -eo pipefail

# retry a command, the network can be unavailable for some seconds
retry() {
    local i
    for i in 1 2 3 4 5; do
        "$@" && return 0
        echo "[!] Command failed (try $i/5) : $*"
        sleep 10
    done
    return 1
}

# Install git and python3
# NEEDRESTART_SUSPEND : do not restart the network services during the installation
retry sudo apt-get update
retry sudo NEEDRESTART_SUSPEND=1 DEBIAN_FRONTEND=noninteractive apt-get install -y git python3-venv python3-pip sshpass

# git clone goad
GOAD_REPO=/home/vagrant/GOAD
clone_goad() {
    rm -rf "$GOAD_REPO"
    git clone https://github.com/Orange-Cyberdefense/GOAD.git "$GOAD_REPO"
}
if [ ! -d "$GOAD_REPO/.git" ]; then
    retry clone_goad
else
    retry git -C "$GOAD_REPO" pull
fi

# Install ansible and pywinrm
retry python3 -m pip install --upgrade pip
retry python3 -m pip install -r "$GOAD_REPO/requirements.yml"

# Install the ansible collections and roles, from github if ansible galaxy is unavailable
GALAXY=/home/vagrant/.local/bin/ansible-galaxy
cd "$GOAD_REPO/ansible"
if ! $GALAXY install -r requirements.yml; then
    echo "[!] Installation from ansible galaxy failed, try from github (this can take several minutes)"
    retry $GALAXY collection install --no-deps -r /home/vagrant/requirements_github.yml
    retry $GALAXY role install -r /home/vagrant/requirements_github.yml
fi

# set color
sudo sed -i '/force_color_prompt=yes/s/^#//g' /home/*/.bashrc
sudo sed -i '/force_color_prompt=yes/s/^#//g' /root/.bashrc
