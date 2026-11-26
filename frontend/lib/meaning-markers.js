// Okabe–Ito colours; each category also has a unique shape and a document label.
export const MEANING_MARKERS = [
  {color:'#0072B2',shape:'circle'}, {color:'#E69F00',shape:'square'},
  {color:'#009E73',shape:'triangle'}, {color:'#CC79A7',shape:'diamond'},
  {color:'#56B4E9',shape:'plus'}, {color:'#D55E00',shape:'cross'},
  {color:'#222222',shape:'hexagon'}, {color:'#8B6508',shape:'star'},
];
export const meaningMarker = index => MEANING_MARKERS[index % MEANING_MARKERS.length];
