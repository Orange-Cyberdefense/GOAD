#!/usr/bin/env bash

venv="$HOME/.goad/.venv"
# present while the installation of the dependencies is not complete
incomplete="$HOME/.goad/.venv_incomplete"

# print the version of a python binary as a number (3.12 -> 312), fail if it is not usable
python_version() {
  "$1" -c 'import sys; print("%d%02d" % sys.version_info[:2])' 2>/dev/null
}

has_venv() {
  "$1" -c 'import venv, ensurepip' >/dev/null 2>&1
}

# Use GOAD_PYTHON if set, else python3.
# If python3 is older than 3.11 prefer a more recent version when one is installed.
find_python() {
  if [ -n "$GOAD_PYTHON" ]; then
    echo "$GOAD_PYTHON"
    return
  fi
  local version
  version=$(python_version python3)
  if [ "${version:-0}" -lt 311 ]; then
    for candidate in python3.13 python3.12 python3.11 python3.14; do
      if [ -n "$(python_version $candidate)" ] && has_venv $candidate; then
        echo "$candidate"
        return
      fi
    done
  fi
  echo python3
}

# install the ansible collections and roles, from github if ansible galaxy is unavailable
install_ansible_requirements() {
  cd ansible || return 1
  ansible-galaxy install -r "$1" && return
  if [ "$1" = "requirements_311.yml" ]; then
    echo "[!] Installation from ansible galaxy failed, try from github (this can take several minutes)"
    ansible-galaxy collection install --no-deps -r requirements_github.yml \
      && ansible-galaxy role install -r requirements_github.yml && return
  fi
  return 1
}

create_venv() {
  local py version requirement_file
  # do not build the venv with its own python when goad.sh is launched from the activated venv
  PATH="${PATH//"$venv/bin:"/}"
  py=$(find_python)
  version=$(python_version "$py")
  if [ -z "$version" ]; then
    echo "[-] $py not found, please install python (3.12 or 3.13 recommended)"
    return 1
  fi
  echo "[*] Python in use : $("$py" --version 2>&1) ($py)"
  if [ "$version" -lt 308 ]; then
    echo "[-] Python >= 3.8 is required, please install a recent version (3.12 or 3.13 recommended)"
    return 1
  elif [ "$version" -lt 311 ]; then
    # ansible-core 2.12
    requirement_file="requirements.yml"
    echo "[!] This python version is old and limits goad to an old ansible version."
    echo "[!] Python 3.12 or 3.13 is recommended : install it and delete $venv to use it."
  else
    # ansible-core 2.18
    requirement_file="requirements_311.yml"
    if [ "$version" -gt 313 ]; then
      echo "[!] The ansible version used by goad officially supports python 3.11 to 3.13."
      echo "[!] In case of ansible error, install python 3.13 and run : rm -r $venv; GOAD_PYTHON=python3.13 ./goad.sh"
    fi
  fi
  if ! has_venv "$py"; then
    echo "[-] venv module is not installed, please install it (debian/ubuntu : sudo apt install python${version:0:1}.$((10#${version:1}))-venv)"
    return 1
  fi

  echo "[+] Create python venv and install dependencies"
  mkdir -p "$HOME/.goad" && touch "$incomplete" || return 1
  "$py" -m venv --clear "$venv" || return 1
  source "$venv/bin/activate"
  export SETUPTOOLS_USE_DISTUTILS=stdlib
  python -m pip install --upgrade pip || return 1
  python -m pip install -r "$requirement_file" || return 1
  (install_ansible_requirements "$requirement_file") || return 1
  rm -f "$incomplete"
}

cd "$(dirname "${BASH_SOURCE[0]}")" || exit 1

# (re)create the venv if it is missing, incomplete, or if its python version was removed by a system upgrade
if [ -f "$incomplete" ] || ! "$venv/bin/python" -c 'import rich' >/dev/null 2>&1; then
  if ! create_venv; then
    echo "[-] Installation of the dependencies failed, fix the error above and relaunch goad.sh to try again"
    exit 1
  fi
fi

# launch the app
source "$venv/bin/activate"
python goad.py "$@"
