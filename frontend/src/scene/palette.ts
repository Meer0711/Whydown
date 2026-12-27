/** Unpainted model by day and by night. Colour is reserved for trouble and for the investigator. */
const DAY = {
  clay: "#f4f4f2", clayDetail: "#c3c8ca", bad: "#c8493f", badDetail: "#8f2f28", slow: "#dda63a", slowDetail: "#a87a1f",
  victim: "#eed3cf", victimDetail: "#cda9a4", path: "#d3d7d8", pathBad: "#dc9c95", bead: "#8d979c", pointer: "#2b5fa8",
  bounce: "#c9ced1", ambient: 2.0, sun: 1.75, shadow: 0.2,
};
export type Palette = typeof DAY;
const NIGHT: Palette = {
  clay: "#8d979f", clayDetail: "#5b656d", bad: "#d2574c", badDetail: "#96382f", slow: "#d5a03c", slowDetail: "#96701f",
  victim: "#8f6a68", victimDetail: "#6b4d4b", path: "#3d474e", pathBad: "#8a4a45", bead: "#9aa6ad", pointer: "#7eaee8",
  bounce: "#39424a", ambient: 1.7, sun: 1.5, shadow: 0.42,
};
export const paletteFor = (night: boolean): Palette => (night ? NIGHT : DAY);
