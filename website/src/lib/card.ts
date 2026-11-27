import type { Quad } from './quad';

// The hero scene is drawn in a virtual 4096 × 2640 box; the phone stands in it at these corners.
export const SCENE_W = 4096;
export const SCENE_H = 2640;
export const PHONE_CORNERS: [number, number][] = [
  [1738, 944], // top left
  [2359, 994], // top right
  [2359, 1984], // bottom right
  [1738, 2052], // bottom left
];

// The plane laid over those corners, in card pixels, and the phone drawn inside it.
export const PLANE_W = 652;
export const PLANE_H = 1024;
export const PHONE_INSET = 76; // left and right
export const PHONE_W = PLANE_W - 2 * PHONE_INSET;

/** The phone's corners inside a scene box at (bx, by) of size bw × bh. */
export const cardQuad = (bx: number, by: number, bw: number, bh: number): Quad =>
  PHONE_CORNERS.map(([x, y]) => ({ x: bx + (x / SCENE_W) * bw, y: by + (y / SCENE_H) * bh })) as Quad;
