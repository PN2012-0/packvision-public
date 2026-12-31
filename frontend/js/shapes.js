// Simple 3D shapes that look like the product, drawn inside the block that the packing engine reserves for it.
import * as THREE from 'three';

const ROUND = 28;

const cylinder = (top, bottom, height, z, open = false) => new THREE.CylinderGeometry(top, bottom, height, ROUND, 1, open)
  .rotateX(Math.PI / 2).translate(0, 0, z);
const block = (x, y, z, at = [0, 0, 0]) => new THREE.BoxGeometry(x, y, z).translate(...at);
const turned = (points) => new THREE.LatheGeometry(points.map(([r, z]) => new THREE.Vector2(r, z)), ROUND).rotateX(Math.PI / 2);

// Each shape fills a cube from -0.5 to 0.5 with its axis along z. Every part: [geometry, how light it is, own colour].
const PARTS = {
  box: () => [[block(1, 1, 1)]],
  carton: () => [[block(1, 1, 1)], [block(1.002, 0.12, 1.004), 1, '#e9d9b8']],
  book: () => [[block(1, 1, 0.12, [0, 0, 0.44])], [block(1, 1, 0.12, [0, 0, -0.44])], [block(0.06, 1, 0.8, [-0.47, 0, 0])],
    [block(0.9, 0.94, 0.8, [0, 0, 0]), 1, '#f4efe2']],
  can: () => [[cylinder(0.49, 0.49, 0.94, 0)], [cylinder(0.5, 0.5, 0.04, 0.48), 1.25], [cylinder(0.5, 0.5, 0.04, -0.48), 1.25]],
  tube: () => [[cylinder(0.5, 0.5, 1, 0, true)], [cylinder(0.36, 0.36, 1, 0, true), 0.65],
    [new THREE.RingGeometry(0.36, 0.5, ROUND).translate(0, 0, 0.5), 1.2], [new THREE.RingGeometry(0.36, 0.5, ROUND).translate(0, 0, -0.5), 1.2]],
  bottle: () => [[turned([[0, -0.5], [0.46, -0.5], [0.5, -0.46], [0.5, 0.05], [0.4, 0.2], [0.17, 0.3], [0.16, 0.4], [0, 0.4]])],
    [cylinder(0.2, 0.2, 0.13, 0.435), 0.6]],
  mug: () => [[turned([[0, -0.5], [0.42, -0.5], [0.42, 0.5], [0.36, 0.5], [0.36, -0.38], [0, -0.38]]).scale(0.95, 1.19, 1).translate(-0.1, 0, 0)],
    [new THREE.TorusGeometry(0.24, 0.05, 8, 18, Math.PI).rotateZ(-Math.PI / 2).rotateX(Math.PI / 2).scale(0.72, 1, 1.1).translate(0.29, 0, 0), 0.8]],
  ball: () => [[new THREE.SphereGeometry(0.5, ROUND, 18)]],
  plate: () => [[turned([[0, -0.5], [0.26, -0.5], [0.5, 0.5], [0.45, 0.5], [0.24, -0.1], [0, -0.1]])]],
  lamp: () => [[cylinder(0.3, 0.33, 0.07, -0.465), 0.6], [cylinder(0.035, 0.035, 0.6, -0.15), 0.6], [cylinder(0.3, 0.5, 0.46, 0.27, true), 1.1]],
  bag: () => {
    const soft = new THREE.SphereGeometry(0.5, ROUND, 18);
    const at = soft.attributes.position;
    const push = (v) => Math.sign(v) * 0.5 * Math.abs(2 * v) ** 0.55;
    for (let i = 0; i < at.count; i += 1) at.setXYZ(i, push(at.getX(i)), push(at.getY(i)), push(at.getZ(i)));
    soft.computeVertexNormals();
    return [[soft]];
  },
};

// Which side of the product its axis runs along: 0 length, 1 width, 2 height.
function axisOf(shape, sides) {
  const order = [0, 1, 2].sort((a, b) => sides[a] - sides[b]);
  if (shape === 'book' || shape === 'plate') return order[0];
  if (shape === 'tube' || shape === 'bottle') return sides[2] === sides[order[2]] ? 2 : order[2];
  // A can is round where two sides are most alike.
  if (shape === 'can') return sides[order[1]] - sides[order[0]] <= sides[order[2]] - sides[order[1]] ? order[2] : order[0];
  return 2;
}

// Meshes for one placed product: `size` along x, y, z after turning, `orientation` such as "lhw" (length along x, height along y).
export function build(shape, size, orientation, color) {
  const at = ['l', 'w', 'h'].map((side) => orientation.indexOf(side)); // where each side of the product points
  const sides = at.map((i) => size[i]);
  const axis = axisOf(shape, sides);
  const rest = [0, 1, 2].filter((i) => i !== axis).sort((a, b) => (shape === 'book' ? sides[b] - sides[a] : a - b));
  const columns = [...rest, axis].map((i) => new THREE.Vector3().setComponent(at[i], size[at[i]]));
  const matrix = new THREE.Matrix4().makeBasis(...columns);
  if (matrix.determinant() < 0) matrix.makeBasis(columns[0].negate(), columns[1], columns[2]);
  return PARTS[shape]().map(([geometry, light = 1, own]) => {
    geometry.applyMatrix4(matrix);
    geometry.computeVertexNormals();
    const material = new THREE.MeshLambertMaterial({ color: own ?? color, side: THREE.DoubleSide });
    material.color.multiplyScalar(light);
    return new THREE.Mesh(geometry, material);
  });
}
