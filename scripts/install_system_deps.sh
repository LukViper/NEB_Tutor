#!/usr/bin/env bash
# Run this in your own terminal (needs your sudo password):
#   ./scripts/install_system_deps.sh
set -euo pipefail

echo "==> Installing Tesseract OCR + English/Nepali packs"
sudo dnf install -y tesseract tesseract-langpack-eng tesseract-langpack-nep \
  || sudo apt-get install -y tesseract-ocr tesseract-ocr-eng tesseract-ocr-nep

echo "==> LLM: set NVIDIA_API_KEY in backend/.env (https://build.nvidia.com/settings)"
echo
tesseract --version | head -3
echo "Done."
