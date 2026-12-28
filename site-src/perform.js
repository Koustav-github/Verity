// The worker's side: gets the canvas from story.js, builds the scene and draws it.
const debug = new URLSearchParams(location.search);

export function perform(createScene) {
  const view = { visible: true, goal: 0, pointer: null };
  onmessage = ({ data }) => {
    Object.assign(view, data);
    if (data.canvas) begin().catch((error) => postMessage({ failed: error.message }));
  };

  async function begin() {
    const fonts = [["IBM Plex Sans Condensed", "plex-condensed-700", 700], ["IBM Plex Mono", "plex-mono-500", 500]];
    await Promise.all(fonts.map(async ([name, file, weight]) => {
      const face = new FontFace(name, `url(/fonts/${file}.woff2)`, { weight });
      self.fonts.add(await face.load());
    })).catch(() => {}); // lettering falls back to a system font
    const stage = await createScene(view);
    if (debug.has("still")) stage.level = stage.levels.length - 1;

    let shown = null, last = null, first = null, calmed = null, gaps = [];
    // At most two frames wait on the graphics card. A longer queue would make the page itself stutter.
    const gl = stage.renderer.getContext(), queue = [];
    function frame(now) {
      requestAnimationFrame(frame);
      while (queue.length && gl.clientWaitSync(queue[0], 0, 0) !== gl.TIMEOUT_EXPIRED) gl.deleteSync(queue.shift());
      if (queue.length > 1) return;
      first ??= now;
      const dt = (now - (last ?? now)) / 1000;
      last = now;
      if (!view.visible) return;
      if (debug.has("still")) stage.render(Math.round(view.goal), Infinity, view.goal < 0.5 ? 0 : 30);
      else if (view.calm) {
        // No travelling: each step is a still picture, drawn again only when something changes.
        const step = Math.round(view.goal), key = [step, view.width, view.height].join();
        if (key !== calmed) stage.render(step, Infinity, 30);
        calmed = key;
      } else {
        if (view.pointer) stage.setPointer(...view.pointer);
        const step = Math.min(dt, 0.1);
        shown = shown === null ? view.goal : shown + (view.goal - shown) * (1 - Math.exp(-step * 7));
        stage.render(shown, step, (now - first) / 1000, queue.length > 0);
      }
      queue.push(gl.fenceSync(gl.SYNC_GPU_COMMANDS_COMPLETE, 0));
      gl.flush();
      if (now === first) requestAnimationFrame(() => postMessage({ ready: true }));
      if (debug.has("debug") && gaps.push(dt * 1000) % 30 === 0) postMessage({ stats: { level: stage.level, gaps } });
    }
    requestAnimationFrame(frame);
  }
}
