import uuid
import asyncio
import os
import subprocess
import json
from fastapi import FastAPI, UploadFile, File, Form
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse
import whisper

app = FastAPI()

app.mount("/static", StaticFiles(directory="static"), name="static")
app.mount("/assets", StaticFiles(directory="assets"), name="assets")

@app.get("/")
async def read_index():
    return FileResponse("index.html")

def get_video_duration(input_path: str) -> float:
    """Get video duration in seconds"""
    cmd = [
        "ffprobe", "-v", "error", "-show_entries",
        "format=duration", "-of",
        "default=noprint_wrappers=1:nokey=1", input_path
    ]
    result = subprocess.run(cmd, capture_output=True, text=True)
    return float(result.stdout.strip())

def get_keyframes(input_path: str):
    """Get list of keyframe timestamps"""
    cmd = [
        "ffprobe", "-select_streams", "v:0", "-show_frames",
        "-show_entries", "frame=pkt_pts_time,pict_type",
        "-of", "csv", input_path
    ]
    result = subprocess.run(cmd, capture_output=True, text=True)
    lines = result.stdout.strip().split('\n')
    keyframes = []
    for line in lines:
        if ',I' in line:
            parts = line.split(',')
            if len(parts) >= 2:
                try:
                    time = float(parts[1])
                    keyframes.append(time)
                except ValueError:
                    pass
    return sorted(keyframes)

def get_segment_info(input_path: str, target_duration: float = 10.0):
    """Calculate segment start times and durations based on keyframes"""
    duration = get_video_duration(input_path)
    keyframes = get_keyframes(input_path)
    segments = []
    current_start = 0.0
    while current_start < duration:
        target_end = min(current_start + target_duration, duration)
        # Find keyframes in [current_start, target_end]
        candidates = [t for t in keyframes if current_start <= t <= target_end]
        if candidates:
            end_time = max(candidates)
        else:
            # Find next keyframe after target_end
            next_keyframes = [t for t in keyframes if t > target_end]
            if next_keyframes:
                end_time = next_keyframes[0]
            else:
                end_time = duration
        segment_duration = end_time - current_start
        segments.append((current_start, segment_duration))
        current_start = end_time
    return segments

def extract_chunk(input_path: str, start_time: float, duration: float, output_mp4: str):
    """Extract a chunk from video"""
    cmd = [
        "ffmpeg", "-i", input_path, "-ss", str(start_time),
        "-t", str(duration), "-c", "copy", output_mp4
    ]
    subprocess.run(cmd, check=True)

# Load Whisper model once
whisper_model = None

def get_whisper_model():
    global whisper_model
    if whisper_model is None:
        whisper_model = whisper.load_model("base")
    return whisper_model

def transcribe_chunk(chunk_path: str, language: str) -> str:
    """Transcribe chunk with Whisper and return VTT content"""
    model = get_whisper_model()
    result = model.transcribe(chunk_path, language=language)
    # Convert to VTT format
    vtt = "WEBVTT\n\n"
    for segment in result['segments']:
        start = segment['start']
        end = segment['end']
        text = segment['text']
        vtt += f"{format_time(start)} --> {format_time(end)}\n{text}\n\n"
    return vtt

def format_time(seconds: float) -> str:
    hours = int(seconds // 3600)
    minutes = int((seconds % 3600) // 60)
    secs = seconds % 60
    return f"{hours:02}:{minutes:02}:{secs:06.3f}"

def burn_subtitles(mp4_path: str, vtt_path: str, output_mp4: str):
    """Burn subtitles into MP4"""
    cmd = [
        "ffmpeg", "-i", mp4_path, "-vf", f"subtitles={vtt_path}",
        "-c:a", "copy", output_mp4
    ]
    subprocess.run(cmd, check=True)

def convert_to_ts(mp4_path: str, ts_path: str):
    """Convert MP4 to TS"""
    cmd = [
        "ffmpeg", "-i", mp4_path, "-c", "copy", ts_path
    ]
    subprocess.run(cmd, check=True)


@app.post("/upload")
async def upload_file(file: UploadFile = File(...), caption_language: str = Form(...)):
    extension = file.filename.split('.')[-1] if '.' in file.filename else ''
    unique_filename = f"{uuid.uuid4().hex}.{extension}"
    input_path = f"assets/{unique_filename}"

    with open(input_path, "wb") as f:
        content = await file.read()
        f.write(content)

    # Generate HLS
    video_id = uuid.uuid4().hex
    hls_dir = f"assets/hls/{video_id}"
    chunks_dir = f"chunks/{video_id}"
    os.makedirs(hls_dir, exist_ok=True)
    os.makedirs(chunks_dir, exist_ok=True)
    output_m3u8 = f"{hls_dir}/output.m3u8"

    # Segment the video into 10-second MP4 chunks
    segment_cmd = [
        "ffmpeg", "-i", input_path, "-f", "segment", "-segment_time", "10",
        "-c", "copy", "-reset_timestamps", "1", f"{chunks_dir}/chunk_%04d.mp4"
    ]
    subprocess.run(segment_cmd, check=True)

    # Get list of chunk files
    chunk_files = sorted([f for f in os.listdir(chunks_dir) if f.startswith("chunk_") and f.endswith(".mp4")])
    num_segments = len(chunk_files)

    # Get durations for each chunk and build M3U8
    m3u8_lines = []
    for i, chunk_file in enumerate(chunk_files):
        chunk_path = os.path.join(chunks_dir, chunk_file)
        duration = get_video_duration(chunk_path)
        m3u8_lines.append(f"#EXT-X-DISCONTINUITY\n")
        m3u8_lines.append(f"#EXTINF:{duration:.3f},\n")
        m3u8_lines.append(f"segment_{i:04d}.ts\n")

    m3u8_content = f"""#EXTM3U
#EXT-X-VERSION:3
#EXT-X-MEDIA-SEQUENCE:0
"""
    m3u8_content += ''.join(m3u8_lines) + "#EXT-X-ENDLIST\n"
    with open(output_m3u8, 'w') as f:
        f.write(m3u8_content)

    # Start processing in background
    asyncio.get_event_loop().run_in_executor(None, process_video_sync, video_id, chunk_files, caption_language)

    # Return immediately so streaming can start
    return {"m3u8": f"hls/{video_id}/output.m3u8", "video_id": video_id}

def process_video_sync(video_id: str, chunk_files: list, caption_language: str):
    """Process each chunk: conditionally transcribe, burn subtitles, convert to TS"""
    hls_dir = f"assets/hls/{video_id}"
    chunks_dir = f"chunks/{video_id}"

    for i, chunk_file in enumerate(chunk_files):
        chunk_mp4 = os.path.join(chunks_dir, chunk_file)

        if caption_language == "none":
            # No captions, convert directly to TS
            ts_path = os.path.join(hls_dir, f"segment_{i:04d}.ts")
            convert_to_ts(chunk_mp4, ts_path)
        else:
            # Transcribe with specified language
            vtt_content = transcribe_chunk(chunk_mp4, caption_language)
            vtt_path = chunk_mp4.replace('.mp4', '.vtt')
            with open(vtt_path, 'w') as f:
                f.write(vtt_content)

            # Burn subtitles
            subtitled_mp4 = chunk_mp4.replace('.mp4', '_sub.mp4')
            burn_subtitles(chunk_mp4, vtt_path, subtitled_mp4)

            # Convert to TS
            ts_path = os.path.join(hls_dir, f"segment_{i:04d}.ts")
            convert_to_ts(subtitled_mp4, ts_path)

@app.get("/status/{video_id}")
async def get_status(video_id: str):
    """Get current M3U8 content and transcoding status"""
    m3u8_path = f"assets/hls/{video_id}/output.m3u8"
    try:
        with open(m3u8_path, 'r') as f:
            content = f.read()
        segments = len([line for line in content.split('\n') if line.endswith('.ts')])
        return {
            "m3u8_content": content,
            "segments_count": segments,
            "is_live": "#EXT-X-ENDLIST" not in content
        }
    except FileNotFoundError:
        return {"error": "M3U8 file not found"}
