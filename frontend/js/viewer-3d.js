// Draws a plan exactly as the backend sent it. z is up, so coordinates are never swapped.
import * as THREE from 'three';
import { OrbitControls } from '../vendor/three/OrbitControls.js';
import { build } from './shapes.js';

const DROP_MS = 450;

// `onPick(id)` is called when someone clicks an item without dragging.
export function createViewer(host, onPick = null) {
  const renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true }); // the page draws the background
  renderer.setPixelRatio(Math.min(devicePixelRatio, 2));
  host.append(renderer.domElement);

  const scene = new THREE.Scene();
  scene.add(new THREE.HemisphereLight('#ffffff', '#8a94a0', 2.2));
  const sun = new THREE.DirectionalLight('#ffffff', 1.6);
  sun.position.set(-300, -500, 900);
  scene.add(sun);

  const camera = new THREE.PerspectiveCamera(40, 1, 1, 100000);
  camera.up.set(0, 0, 1); // must be set before OrbitControls reads it
  const controls = new OrbitControls(camera, renderer.domElement);
  // One finger: sideways turns the view, up and down scrolls the page. Two fingers zoom and turn.
  renderer.domElement.style.touchAction = 'pan-y';
  controls.touches.TWO = THREE.TOUCH.DOLLY_ROTATE;
  const content = new THREE.Group();
  scene.add(content);
  let steps = []; // one entry per placement, in loading order: { id, mesh, edges, z }
  let frame = 0;
  let reach = 0; // how far away an item starts
  let entry = 'z'; // items come in from above, or through a door at the far end of x

  const still = () => matchMedia('(prefers-reduced-motion: reduce)').matches;
  const draw = () => renderer.render(scene, camera);
  controls.addEventListener('change', draw);
  if (onPick) {
    let down = null;
    renderer.domElement.addEventListener('pointerdown', (e) => { down = [e.clientX, e.clientY]; });
    renderer.domElement.addEventListener('pointerup', (e) => {
      if (!down || Math.hypot(e.clientX - down[0], e.clientY - down[1]) > (e.pointerType === 'touch' ? 10 : 4)) return;
      const area = renderer.domElement.getBoundingClientRect();
      const ray = new THREE.Raycaster();
      ray.setFromCamera(new THREE.Vector2(((e.clientX - area.left) / area.width) * 2 - 1,
        1 - ((e.clientY - area.top) / area.height) * 2), camera);
      const hit = ray.intersectObjects(steps.filter((s) => s.mesh.visible).map((s) => s.mesh))[0];
      if (hit) onPick(steps.find((s) => s.mesh === hit.object.parent).id);
    });
  }
  // How far to stand back, relative to the size of the content, so that it fits the narrower side of the view.
  function fit() {
    const halfAngle = THREE.MathUtils.degToRad(camera.fov / 2);
    return 1 / Math.sin(Math.min(halfAngle, Math.atan(Math.tan(halfAngle) * camera.aspect)));
  }
  function resize() {
    const { clientWidth: w, clientHeight: h } = host;
    if (!w || !h) return;
    renderer.setSize(w, h);
    const before = fit();
    camera.aspect = w / h;
    camera.updateProjectionMatrix();
    camera.position.sub(controls.target).multiplyScalar(fit() / before).add(controls.target); // the same part stays in sight
  }
  new ResizeObserver(() => { resize(); draw(); }).observe(host);

  // The outline of a block and, with a colour, the shape inside it.
  function block(size, position, color = null, shape = 'box', orientation = 'lwh') {
    const geometry = new THREE.BoxGeometry(...size);
    const at = size.map((s, i) => position[i] + s / 2); // position_mm is a corner, not the centre
    const edges = new THREE.LineSegments(
      new THREE.EdgesGeometry(geometry), new THREE.LineBasicMaterial({ color: '#1d2733' }));
    edges.position.set(...at);
    content.add(edges);
    if (!color) return null;
    const mesh = new THREE.Group();
    mesh.add(...build(shape, size, orientation, color));
    mesh.position.set(...at);
    content.add(mesh);
    const line = ['box', 'carton'].includes(shape) ? '#1d2733' : '#a3afc0'; // faint around a shape that does not fill its block
    edges.material.color.set(line);
    return { mesh, edges, line, x: at[0], z: at[2] };
  }

  function settle() {
    cancelAnimationFrame(frame);
    for (const s of steps) s.mesh.position[entry] = s.edges.position[entry] = s[entry];
  }

  // Moves one item between its real position and a point outside: above the box, or beyond the door.
  function travel(step, distance, leaving = false) {
    const started = performance.now();
    const tick = (now) => {
      const time = Math.min(1, (now - started) / DROP_MS);
      const away = leaving ? time ** 2 : (1 - time) ** 2;
      step.mesh.position[entry] = step.edges.position[entry] = step[entry] + distance * away;
      if (leaving && time === 1) step.mesh.visible = step.edges.visible = false;
      draw();
      if (time < 1) frame = requestAnimationFrame(tick);
    };
    tick(started);
  }

  return {
    // Shows the first `count` items and faint outlines of the rest.
    // The last item shown is highlighted when `highlight` is set.
    setStep(count, { highlight = false, animate = false } = {}) {
      settle();
      steps.forEach((s, i) => {
        const current = highlight && i === count - 1;
        const pending = i >= count;
        s.mesh.visible = !pending;
        for (const part of s.mesh.children) part.material.emissive.set(current ? '#2a2a2a' : '#000000');
        // Draw the current outline over everything, so an item behind another can still be found.
        s.edges.material.color.set(current ? '#d6006c' : pending ? '#b4bdc6' : s.line);
        s.edges.material.depthTest = !current;
        s.edges.renderOrder = current ? 1 : 0;
      });
      host.dataset.shown = steps.slice(0, count).map((s) => s.id).join(' ');
      if (animate && count > 0 && !still()) {
        travel(steps[count - 1], reach);
      }
      draw();
    },

    // Outlines one item, so it can be found from the list or after a click.
    mark(id) {
      for (const s of steps) {
        const chosen = s.id === id;
        s.edges.material.color.set(chosen ? '#d6006c' : s.mesh.visible ? s.line : '#b4bdc6');
        s.edges.material.depthTest = !chosen;
        s.edges.renderOrder = chosen ? 1 : 0;
      }
      draw();
    },

    // `placements` must be in loading order.
    // `shapeOf(id)` names a shape of shapes.js.
    show(innerSize, placements, colorOf, { door = false, shapeOf = () => 'box' } = {}) {
      settle();
      entry = door ? 'x' : 'z';
      clear();
      block(innerSize, [0, 0, 0], null);
      steps = placements.map((p) => add(p, colorOf(p.item_id), shapeOf(p.item_id)));
      reach = innerSize[door ? 0 : 2];
      host.dataset.shown = steps.map((s) => s.id).join(' ');
      aim(innerSize, door);
      draw();
    },

    // Shows one state of a box. `styles[id]` can set { color, outline, shape }.
    // `move` is { id, leaving }: that item travels in or out.
    showState(innerSize, placements, styles, { move = null, keepView = false } = {}) {
      settle();
      entry = 'z';
      clear();
      block(innerSize, [0, 0, 0], null);
      steps = placements.map((p) => {
        const { color, outline, shape } = styles[p.item_id];
        const step = add(p, color, shape);
        if (outline) {
          step.edges.material.color.set(outline);
          step.edges.material.depthTest = false;
          step.edges.renderOrder = 1;
        }
        return step;
      });
      host.dataset.shown = placements.filter((p) => !(move?.leaving && move.id === p.item_id)).map((p) => p.item_id).join(' ');
      if (!keepView) aim(innerSize, false);
      const moving = move && steps.find((s) => s.id === move.id);
      if (moving && still()) moving.mesh.visible = moving.edges.visible = !move.leaving;
      else if (moving) travel(moving, innerSize[2] * 1.2, move.leaving);
      draw();
    },
  };

  function clear() {
    content.traverse((o) => { o.geometry?.dispose(); o.material?.dispose(); });
    content.clear();
  }

  function add(p, color, shape) {
    return { id: p.item_id, ...block(p.size_mm, p.position_mm, color, shape, p.orientation) };
  }

  function aim([x, y, z], fromDoor) {
    resize();
    const distance = (Math.hypot(x, y, z) / 2) * fit();
    controls.target.set(x / 2, y / 2, z / 2);
    camera.position.set(fromDoor ? 0.51 : -0.51, -0.69, 0.51).multiplyScalar(distance).add(controls.target);
    controls.update();
  }
}
