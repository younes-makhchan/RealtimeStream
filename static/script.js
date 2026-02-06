function greet() {
    alert("Hello from FastAPI!");
}

document.getElementById('uploadForm').addEventListener('submit', async (e) => {
    e.preventDefault();
    const formData = new FormData(e.target);
    const response = await fetch('/upload', {
        method: 'POST',
        body: formData
    });
    const result = await response.json();
    const video = document.getElementById('videoPlayer');
    const videoSrc = `/assets/${result.m3u8}`;
    
    const player = videojs('videoPlayer');
    player.src({
      src: videoSrc,
      type: 'application/x-mpegURL'
    });
});