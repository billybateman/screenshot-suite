
#!/bin/bash
# Build a Lambda Layer skeleton for Chromium & Python deps.
# NOTE: This script is a starting point. Playwright's browser binaries are large and
# often require building on an Amazon Linux environment or using a prebuilt layer.

set -e
LAYER_DIR=layer
PYVER=python
rm -rf $LAYER_DIR
mkdir -p $LAYER_DIR/python
pip install -r requirements.txt -t $LAYER_DIR/python
# You must install a compatible chromium binary into layer (manual step)
echo "Put chromium binaries into $LAYER_DIR/bin or use a prepared layer."
zip -r lambda_layer.zip $LAYER_DIR
echo "Created lambda_layer.zip - edit to include chromium binaries suitable for AWS Lambda."
