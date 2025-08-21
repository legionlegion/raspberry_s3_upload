#!/usr/bin/env python3
"""
Mac Audio Recording Test
Tests microphone setup and recording functionality
"""

import os
import sys
import time
import wave
import pyaudio
from datetime import datetime

# Default audio settings
DEFAULT_SAMPLE_RATE = 44100
DEFAULT_CHANNELS = 1
DEFAULT_CHUNK_SIZE = 2048
FORMAT = pyaudio.paInt16

def log_message(message: str):
    """Print timestamped message"""
    timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    print(f"[{timestamp}] {message}")

def list_audio_devices():
    """List all available audio devices"""
    p = pyaudio.PyAudio()
    
    log_message("Available audio devices:")
    log_message("=" * 50)
    
    for i in range(p.get_device_count()):
        try:
            dev_info = p.get_device_info_by_index(i)
            if dev_info['maxInputChannels'] > 0:
                log_message(f"Input Device {i}: {dev_info['name']}")
                log_message(f"  - Max Input Channels: {dev_info['maxInputChannels']}")
                log_message(f"  - Default Sample Rate: {dev_info['defaultSampleRate']}")
                log_message(f"  - Host API: {dev_info['hostApi']}")
                log_message("")
        except Exception as e:
            log_message(f"Error getting device {i} info: {e}")
    
    try:
        default_input = p.get_default_input_device_info()
        log_message(f"Default Input Device: {default_input['name']} (index: {default_input['index']})")
    except Exception as e:
        log_message(f"No default input device: {e}")
    
    p.terminate()

def test_recording(duration=5, device_index=None):
    """Test recording for specified duration"""
    p = pyaudio.PyAudio()
    
    try:
        # Get device info
        if device_index is None:
            try:
                default_info = p.get_default_input_device_info()
                device_index = default_info['index']
                log_message(f"Using default input device: {default_info['name']}")
            except Exception as e:
                log_message(f"No default input device: {e}")
                log_message("Available devices:")
                list_audio_devices()
                return False
        
        # Get device info
        dev_info = p.get_device_info_by_index(device_index)
        sample_rate = int(dev_info.get('defaultSampleRate', DEFAULT_SAMPLE_RATE))
        channels = DEFAULT_CHANNELS
        chunk_size = DEFAULT_CHUNK_SIZE
        
        log_message(f"Recording settings:")
        log_message(f"  - Device: {dev_info['name']}")
        log_message(f"  - Sample Rate: {sample_rate} Hz")
        log_message(f"  - Channels: {channels}")
        log_message(f"  - Chunk Size: {chunk_size}")
        log_message(f"  - Duration: {duration} seconds")
        
        # Create output directory
        output_dir = os.path.join(os.path.dirname(__file__), "..", "temp_recordings")
        os.makedirs(output_dir, exist_ok=True)
        
        # Generate filename
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        filename = f"test_recording_{timestamp}.wav"
        output_path = os.path.join(output_dir, filename)
        
        # Open stream
        stream = p.open(
            format=FORMAT,
            channels=channels,
            rate=sample_rate,
            input=True,
            frames_per_buffer=chunk_size,
            input_device_index=device_index
        )
        
        log_message(f"Starting test recording...")
        log_message(f"Speak into your microphone for {duration} seconds...")
        
        # Record audio
        frames = []
        total_chunks = int(sample_rate / chunk_size * duration)
        
        for i in range(total_chunks):
            try:
                data = stream.read(chunk_size, exception_on_overflow=False)
                frames.append(data)
                
                # Show progress
                if i % 50 == 0:
                    progress = (i / total_chunks) * 100
                    log_message(f"Recording progress: {progress:.1f}%")
                    
            except Exception as e:
                log_message(f"[WARN] Recording error: {e}")
        
        # Stop and close stream
        stream.stop_stream()
        stream.close()
        
        # Save to WAV file
        with wave.open(output_path, 'wb') as wf:
            wf.setnchannels(channels)
            wf.setsampwidth(p.get_sample_size(FORMAT))
            wf.setframerate(sample_rate)
            wf.writeframes(b''.join(frames))
        
        log_message(f"Test recording completed!")
        log_message(f"File saved: {output_path}")
        
        # Show file info
        file_size = os.path.getsize(output_path)
        log_message(f"File size: {file_size} bytes ({file_size/1024:.1f} KB)")
        
        return True
        
    except Exception as e:
        log_message(f"[ERROR] Test recording failed: {e}")
        return False
        
    finally:
        p.terminate()

def main():
    """Main test function"""
    log_message("Mac Audio Recording Test")
    log_message("=" * 30)
    
    # List available devices
    list_audio_devices()
    
    print("\n" + "=" * 50)
    
    # Test recording
    duration = 5  # 5 seconds
    if len(sys.argv) > 1:
        try:
            duration = int(sys.argv[1])
        except ValueError:
            log_message("Invalid duration. Using 5 seconds.")
    
    log_message(f"Starting {duration}-second test recording...")
    success = test_recording(duration)
    
    if success:
        log_message("✅ Test recording successful!")
        log_message("Your microphone setup is working correctly.")
    else:
        log_message("❌ Test recording failed!")
        log_message("Please check your microphone permissions and settings.")
    
    log_message("\nTo run the full recorder:")
    log_message("  python3 scripts/mac_recorder.py")

if __name__ == "__main__":
    main()
