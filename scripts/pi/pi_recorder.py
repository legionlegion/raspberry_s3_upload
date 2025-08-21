#!/usr/bin/env python3
"""
Raspberry Pi 5 Audio Recorder and S3 Uploader
Records audio from microphone during specified hours and uploads to S3
"""

import os
import sys
import time
import wave
import pyaudio
import threading
from queue import Queue
from datetime import datetime, time as dt_time
from typing import TYPE_CHECKING, TypedDict
import boto3
from dotenv import load_dotenv

if TYPE_CHECKING:
    from mypy_boto3_s3 import S3Client

# Configuration
# RECORDING_HOURS = ("09:00", "18:00")  # 9 AM to 6 PM with minute precision
RECORDING_HOURS = ("00:00", "23:59")  # 24-hour format with minutes
RECORDING_DURATION = 3600  # seconds

# Default audio settings (can be overridden by environment or device defaults)
DEFAULT_SAMPLE_RATE = 44100
DEFAULT_CHANNELS = 1
DEFAULT_CHUNK_SIZE = 2048  # larger buffer helps avoid input overflow
FORMAT = pyaudio.paInt16

# Directories
DIR_SCRIPT = os.path.dirname(os.path.realpath(__file__))
DIR_LOGGING = os.path.join(DIR_SCRIPT, "..", "..", "logs")
DIR_TEMP_RECORDINGS = os.path.join(DIR_SCRIPT, "..", "..", "temp_recordings")

class Config(TypedDict):
    AWS_ACCESS_KEY_ID: str
    AWS_SECRET_ACCESS_KEY: str
    S3_BUCKET_NAME: str
    S3_OBJECT_KEY_PREFIX: str

upload_queue: "Queue[tuple[str, str]]" = Queue()

def log_message(message: str):
    """Log messages with timestamp to daily log file"""
    log_dir = os.path.expanduser(DIR_LOGGING)
    os.makedirs(log_dir, exist_ok=True)
    today_date = datetime.now().strftime("%Y-%m-%d")
    log_file = os.path.join(log_dir, f"pi_recorder_{today_date}.log")

    with open(log_file, "a") as f:
        timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        f.write(f"[{timestamp}] {message}\n")
    
    # Also print to console for debugging
    print(f"[{timestamp}] {message}")

def get_config() -> Config:
    """Load configuration from environment variables"""
    load_dotenv()

    config: Config = {
        'AWS_ACCESS_KEY_ID': "",
        'AWS_SECRET_ACCESS_KEY': "",
        'S3_BUCKET_NAME': "",
        'S3_OBJECT_KEY_PREFIX': ""
    }
    
    for env_var in config.keys():
        value = os.environ.get(env_var, None) 
        print("Value: " + env_var + value)
        if value is None:
            log_message(f"Environment variable '{env_var}' not set! Exiting...")
            sys.exit(1)
        config[env_var] = value
    
    log_message(f"Configuration loaded. S3 Bucket: {config.get('S3_BUCKET_NAME')}")
    return config

def is_recording_time() -> bool:
    """Check if current time is within recording hours"""
    now = datetime.now().time()
    
    # Parse start and end times from hh:mm format
    start_hour, start_minute = map(int, RECORDING_HOURS[0].split(':'))
    end_hour, end_minute = map(int, RECORDING_HOURS[1].split(':'))
    
    start_time = dt_time(start_hour, start_minute)
    end_time = dt_time(end_hour, end_minute)
    
    # Add a 1-second buffer to prevent rapid looping near end time
    # If we're within 1 second of the end time, consider it outside recording hours
    now_seconds = now.hour * 3600 + now.minute * 60 + now.second
    end_seconds = end_time.hour * 3600 + end_time.minute * 60 + end_time.second
    
    # If we're within 1 second of end time, return False
    if end_seconds - now_seconds <= 5:
        return False
    
    return start_time <= now <= end_time

def calculate_remaining_duration() -> int:
    """Calculate optimal recording duration based on time remaining until end of recording hours"""
    now = datetime.now()
    
    # Parse end time from hh:mm format
    end_hour, end_minute = map(int, RECORDING_HOURS[1].split(':'))
    end_time = now.replace(hour=end_hour, minute=end_minute, second=0, microsecond=0)
    
    # If we're past the end time today, return 0 (no recording)
    if now >= end_time:
        return 0
    
    # Calculate seconds remaining until end time
    time_remaining = (end_time - now).total_seconds()
    
    # Use the smaller of: remaining time or default recording duration
    remaining_duration = min(int(time_remaining), RECORDING_DURATION)
    
    log_message(f"Time remaining until end of recording hours: {time_remaining:.0f}s")
    log_message(f"Optimal recording duration: {remaining_duration}s")
    
    return remaining_duration

def _int_from_env(name: str, default: int) -> int:
    try:
        value = os.getenv(name, "")
        return int(value) if value else default
    except Exception:
        return default

def resolve_input_device_index(p: pyaudio.PyAudio) -> int | None:
    try:
        # First try to get default input device
        info = p.get_default_input_device_info()
        device_index = int(info["index"])
        log_message(f"Default input device found: {info['name']} (index: {device_index})")
        return device_index
    except Exception as e:
        log_message(f"Default input device not found: {e}")
        
        # Fallback: search for any input device
        try:
            for i in range(p.get_device_count()):
                dev_info = p.get_device_info_by_index(i)
                if dev_info['maxInputChannels'] > 0:
                    log_message(f"Found input device: {dev_info['name']} (index: {i})")
                    return i
        except Exception as e2:
            log_message(f"Failed to find any input device: {e2}")
        
        return None

def get_audio_settings(p: pyaudio.PyAudio) -> tuple[int, int, int, int | None]:
    """Determine audio settings, preferring env, then device defaults."""
    device_index = resolve_input_device_index(p)

    # sample rate
    sr_env = os.getenv("AUDIO_SAMPLE_RATE", "").strip()
    if sr_env.isdigit():
        sample_rate = int(sr_env)
    else:
        if device_index is not None:
            try:
                dev_info = p.get_device_info_by_index(device_index)
                log_message(f"Dev info {dev_info}")
                sample_rate = int(dev_info.get("defaultSampleRate", DEFAULT_SAMPLE_RATE))
                log_message(f"Using MIC sample rate: {sample_rate}")

            except Exception:
                log_message("Exception: Using default sample rate")
                sample_rate = DEFAULT_SAMPLE_RATE
        else:
            log_message("Using default sample rate")
            sample_rate = DEFAULT_SAMPLE_RATE

    channels   = _int_from_env("AUDIO_CHANNELS", DEFAULT_CHANNELS)
    chunk_size = _int_from_env("AUDIO_CHUNK_SIZE", DEFAULT_CHUNK_SIZE)

    return sample_rate, channels, chunk_size, device_index

def reset_audio_devices():
    """Reset audio devices to clear any stuck states"""
    try:
        log_message("Resetting audio devices...")
        
        # Force close any existing PyAudio instances
        import subprocess
        subprocess.run(["pkill", "-f", "python.*pyaudio"], capture_output=True)
        time.sleep(1)  # Give time for cleanup
        
        # More gentle approach - don't remove USB audio driver completely
        try:
            # Just reload ALSA configuration instead of removing modules
            subprocess.run(["sudo", "alsactl", "restore"], capture_output=True)
            time.sleep(2)
            log_message("ALSA configuration restored")
        except Exception as e:
            log_message(f"[WARN] ALSA restore failed: {e}")
        
        log_message("Audio devices reset completed")
        
    except Exception as e:
        log_message(f"[WARN] Audio device reset error: {e}")

def record_audio(duration: int, output_filename: str, sample_rate: int, channels: int, chunk_size: int, device_index: int, p: pyaudio) -> bool:
    """Record audio for specified duration and save as WAV file"""
    stream = None
    try:
        # Create temp recordings directory
        os.makedirs(DIR_TEMP_RECORDINGS, exist_ok=True)
        output_path = os.path.join(DIR_TEMP_RECORDINGS, output_filename)

        # Open stream
        stream = p.open(
            format=FORMAT,
            channels=channels,
            rate=sample_rate,
            input=True,
            frames_per_buffer=chunk_size,
            input_device_index=device_index if device_index is not None else None,
        )
        
        log_message(
            f"Starting recording for {duration} seconds"
        )
        
        total_chunks = int(sample_rate / chunk_size * duration)
        with wave.open(output_path, 'wb') as wf:
            wf.setnchannels(channels)
            wf.setsampwidth(p.get_sample_size(FORMAT))
            wf.setframerate(sample_rate)
            for i in range(total_chunks):
                try:
                    data = stream.read(chunk_size, exception_on_overflow=False)
                    wf.writeframes(data)   # write directly to file
                    # Flush underlying file buffer every few chunks
                    if i % 100 == 0:  # adjust frequency if needed
                        wf._file.flush()
                        os.fsync(wf._file.fileno())
                except Exception as e:
                    # Log and continue to avoid bailing out on transient overflows
                    log_message(f"[WARN] stream.read issue (continuing): {e}")
        
        log_message(f"Recording completed: {output_filename}")
        return True
        
    except Exception as e:
        log_message(f"[ERROR] Recording failed: {e}")
        return False
    finally:
        # Always cleanup stream properly
        if stream is not None:
            try:
                stream.stop_stream()
                stream.close()
                log_message("Audio stream properly closed")
            except Exception as e:
                log_message(f"[WARN] Stream cleanup error: {e}")

def upload_to_s3(client: "S3Client", config: Config, file_path: str, file_name: str):
    """Upload WAV file to S3 with timeout and retry logic"""
    max_retries = 1
    timeout_seconds = 30
    
    for attempt in range(max_retries):
        try:
            created_at = datetime.now().isoformat()
            s3_key = f"{config['S3_OBJECT_KEY_PREFIX']}{created_at}/{file_name}"
            
            log_message(f"Uploading {file_name} to S3... (attempt {attempt + 1}/{max_retries})")
            
            # Create a new client with timeout for this upload
            upload_client = boto3.client(
                's3',
                aws_access_key_id=config['AWS_ACCESS_KEY_ID'],
                aws_secret_access_key=config["AWS_SECRET_ACCESS_KEY"],
                config=boto3.session.Config(
                    connect_timeout=timeout_seconds,
                    read_timeout=timeout_seconds
                )
            )
            
            upload_client.upload_file(
                Filename=file_path,
                Bucket=config['S3_BUCKET_NAME'],
                Key=s3_key
            )
            log_message(f"File {file_name} uploaded successfully!")
            
            # Clean up local file after successful upload
            os.remove(file_path)
            log_message(f"Local file {file_name} removed")
            return True  # Success
            
        except Exception as e:
            log_message(f"[ERROR] Upload failed for {file_name} (attempt {attempt + 1}/{max_retries}): {e}")
            if attempt < max_retries:
                wait_time = (attempt + 1) * 5  # Exponential backoff: 5s, 10s, 15s
                log_message(f"Retrying in {wait_time} seconds...")
                time.sleep(wait_time)
            else:
                log_message(f"Upload failed permanently for {file_name} after {max_retries} attempts")
                return False  # Permanent failure

def _uploader_worker(config: Config, client: "S3Client"):
    while True:
        item = upload_queue.get()
        if item is None:
            upload_queue.task_done()
            break
        file_path, file_name = item
        try:
            success = upload_to_s3(client, config, file_path, file_name)
            if not success:
                # If upload failed permanently, move file to a failed uploads directory
                failed_dir = os.path.join(DIR_SCRIPT, "..", "failed_uploads")
                os.makedirs(failed_dir, exist_ok=True)
                failed_path = os.path.join(failed_dir, file_name)
                try:
                    os.rename(file_path, failed_path)
                    log_message(f"Moved failed upload {file_name} to failed_uploads/")
                except Exception as e:
                    log_message(f"[ERROR] Could not move failed file {file_name}: {e}")
        except Exception as e:
            log_message(f"[ERROR] Upload worker error for {file_name}: {e}")
        finally:
            upload_queue.task_done()

def record_and_upload_session(config: Config, client: "S3Client", p: pyaudio.PyAudio):
    """Record for one session duration and upload"""
    # Calculate optimal duration based on time remaining
    remaining_duration = calculate_remaining_duration()
    
    if remaining_duration <= 0:
        log_message("No time remaining for recording, skipping session")
        return
    
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    filename = f"recording_{timestamp}.wav"
    
    sample_rate, channels, chunk_size, device_index = get_audio_settings(p)
    
    # Check if device is available before attempting to record
    if device_index is None:
        log_message("No audio input device available, skipping recording session")
        return
    
    log_message(
        f"Microphone config: rate={sample_rate}Hz, channels={channels}, chunk={chunk_size}, device={device_index}"
    )

    if record_audio(remaining_duration, filename, sample_rate, channels, chunk_size, device_index, p):
        file_path = os.path.join(DIR_TEMP_RECORDINGS, filename)
        upload_queue.put((file_path, filename))
        log_message(f"Enqueued upload: {filename}")
    else:
        log_message("Recording session failed, skipping upload")

def main():
    """Main function - runs continuously during recording hours"""
    log_message("Pi Audio Recorder started!")
    
    # Reset audio devices on startup to clear any stuck states from previous runs
    reset_audio_devices()
    
    config = get_config()
        
    client: S3Client = boto3.client(
        's3',
        aws_access_key_id=config['AWS_ACCESS_KEY_ID'],
        aws_secret_access_key=config["AWS_SECRET_ACCESS_KEY"]
    )
    
    # Reuse one PyAudio instance for minimal gaps
    p = pyaudio.PyAudio()
    
    # Start background uploader if not deferring to exit
    uploader_thread: threading.Thread | None = None
    uploader_thread = threading.Thread(target=_uploader_worker, args=(config, client), daemon=True)
    uploader_thread.start()
    
    log_message(f"Recording hours: {RECORDING_HOURS[0]} - {RECORDING_HOURS[1]}")
    log_message(f"Recording duration per session: {RECORDING_DURATION} seconds")
    
    try:
        while is_recording_time():
            try:
                log_message("Starting recording session...")
                record_and_upload_session(config, client, p)
                
            except Exception as e:
                log_message(f"[ERROR] Unexpected error: {e}")
                time.sleep(10)  # Simple delay after any error
                
    except KeyboardInterrupt:
        log_message("Recording stopped by user")
            
    # Graceful shutdown
    finally:
        try:
            log_message("Starting graceful shutdown...")
            
            # Upload any remaining files in temp_recordings
            temp_dir = os.path.join(DIR_SCRIPT, "..", "..", "temp_recordings")
            if os.path.exists(temp_dir):
                for file_name in os.listdir(temp_dir):
                    if file_name.endswith('.wav'):
                        log_message(f"Adding un-uploaded file: {file_name}")
                        file_path = os.path.join(temp_dir, file_name)
                        if os.path.isfile(file_path):
                            upload_queue.put((file_path, file_name))

            log_message("Waiting for pending uploads to finish...")
            upload_queue.join()
            # Signal uploader thread to exit
            upload_queue.put(None)
            if uploader_thread is not None:
                uploader_thread.join(timeout=5)
                
        except Exception as e:
            log_message(f"[ERROR] Shutdown error: {e}")
        finally:
            p.terminate()
            log_message("Shutdown completed")

if __name__ == "__main__":
    main() 