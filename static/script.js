function greet() {
    alert("Hello from FastAPI!");
}

document.getElementById('uploadForm').addEventListener('submit', async (e) => {
    e.preventDefault();

    // Show loading spinner, hide video player, and disable button
    const spinner = document.getElementById('loadingSpinner');
    const uploadButton = document.getElementById('uploadButton');
    const videoContainer = document.getElementById('videoPlayer');

    spinner.style.display = 'block';
    uploadButton.disabled = true;
    uploadButton.textContent = 'Uploading...';

    try {
        const formData = new FormData(e.target);
        const response = await fetch('/upload', {
            method: 'POST',
            body: formData
        });
        const result = await response.json();
        const videoSrc = `/assets/${result.m3u8}`;

        const player = videojs('videoPlayer');
        player.src({
          src: videoSrc,
          type: 'application/x-mpegURL'
        });

        // Show video player when ready
        player.ready(() => {
            videoContainer.style.display = 'block';
        });
    } catch (error) {
        console.error('Upload failed:', error);
        alert('Upload failed. Please try again.');
        // Re-show video player on error
        videoContainer.style.display = 'block';
    } finally {
        // Hide loading spinner and re-enable button
        spinner.style.display = 'none';
        videoContainer.style.display = 'block';
        uploadButton.disabled = false;
        uploadButton.textContent = 'Upload Video';
    }
});
