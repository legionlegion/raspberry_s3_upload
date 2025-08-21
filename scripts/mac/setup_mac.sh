#!/bin/bash

echo "Setting up Mac Audio Recorder..."

# Check if Homebrew is installed
if ! command -v brew &> /dev/null; then
    echo "Homebrew not found. Installing Homebrew..."
    /bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"
else
    echo "Homebrew found. Updating..."
    brew update
fi

# Install portaudio (required for PyAudio)
echo "Installing portaudio..."
brew install portaudio

# Install Python dependencies
echo "Installing Python dependencies..."

# Create virtual environment for Mac
echo "Creating virtual environment..."
python3 -m venv mac_recorder_env
source mac_recorder_env/bin/activate

# Install PyAudio first (requires portaudio to be installed)
echo "Installing PyAudio..."
pip install pyaudio

# Install other dependencies
echo "Installing other dependencies..."
pip install boto3 python-dotenv mypy-boto3-s3

echo "Virtual environment created and dependencies installed!"
echo "To activate: source mac_recorder_env/bin/activate"

# Create necessary directories
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(dirname "$(dirname "$SCRIPT_DIR")")"

# Create directories relative to project root
mkdir -p "$PROJECT_ROOT/logs"
mkdir -p "$PROJECT_ROOT/temp_recordings"
mkdir -p "$PROJECT_ROOT/failed_uploads"

echo "Setup complete!"
echo ""
echo "To run the recorder:"
echo "  source mac_recorder_env/bin/activate"
echo "  python3 scripts/mac/mac_recorder.py"
echo ""
echo "Make sure to:"
echo "  1. Edit .env file with your AWS credentials"
echo "  2. Grant microphone permissions to Terminal/your terminal app"
echo "  3. Test with: source mac_recorder_env/bin/activate && python3 scripts/mac/mac_test_recording.py"
