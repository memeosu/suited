# Demo video

`index.html` is a 30-second demo whose every frame is a pure function of time
(`window.render(t)`). Open it in a browser to preview it in real time.

Render it frame by frame with Playwright and ffmpeg:

```bash
NODE_PATH=$(npm root -g) node demo/render.mjs          # demo/out/suited-demo.mp4
NODE_PATH=$(npm root -g) node demo/render.mjs --stills 6.5,25.5
```

Set `CHROMIUM` to a browser path if Playwright cannot find its own.

If `audio/soundtrack.mp3` exists, the render adds it to the MP4, levelled to
-16 LUFS with a short fade at each end. The track is an instrumental generated
with ElevenLabs Music v2.5 through Higgsfield. The GIF and WebP are silent.

The README and portfolio animations come from the MP4:

```bash
ffmpeg -i demo/out/suited-demo.mp4 -vf "fps=10,scale=600:338:flags=lanczos,palettegen=max_colors=128:stats_mode=diff" pal.png
ffmpeg -i demo/out/suited-demo.mp4 -i pal.png -lavfi "fps=10,scale=600:338:flags=lanczos[x];[x][1:v]paletteuse=dither=bayer:bayer_scale=5:diff_mode=rectangle" suited.gif
ffmpeg -i demo/out/suited-demo.mp4 -vf "fps=12,scale=600:338:flags=lanczos" -c:v libwebp_anim -q:v 92 -preset picture -loop 0 suited.webp
```

Screenshots in `assets/` are taken from the running app. The figures in the
"under the hood" scene come from `docs/BENCHMARKS*.md` and the coach eval.
