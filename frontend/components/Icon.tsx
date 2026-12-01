// Icônes au trait, sans dépendance. currentColor pour suivre le texte.

const paths: Record<string, string> = {
  // Berline vue de profil : carrosserie, vitres avant / arrière, deux roues. Cadre ~19 × 14, centré
  // (proportions voisines de heart, home, plane).
  car: "M4.5 16.8H3.2a.7.7 0 0 1-.7-.7v-3c0-.8.5-1.4 1.2-1.6L7 10l2.5-4.2c.3-.5.8-.8 1.4-.8h4.4c.6 0 1.1.3 1.4.7l2.8 4.3 1.2.4c.5.2.8.7.8 1.2v4.5a.7.7 0 0 1-.7.7h-1.3 M9.1 16.8h5.8 M7 10h12.5 M13 5v5 M6.8 16.8m-2.3 0a2.3 2.3 0 1 0 4.6 0a2.3 2.3 0 1 0 -4.6 0 M17.2 16.8m-2.3 0a2.3 2.3 0 1 0 4.6 0a2.3 2.3 0 1 0 -4.6 0",
  heart: "M12 20s-7-4.5-7-10a4 4 0 0 1 7-2.5A4 4 0 0 1 19 10c0 5.5-7 10-7 10z",
  home: "M4 11l8-7 8 7v9H4z M10 20v-5h4v5",
  // Avion de ligne vu de dessus, nez en haut (assurance voyage) : fuselage, ailes en flèche, empennage.
  // Dessin original, symétrique autour de x = 12 ; cadre ~17,6 × 18.
  plane: "M12 2.5c1 0 1.7 1 1.7 2.3V9.4l7.1 3.8v1.9l-7.1-2.1v4.3l2.1 1.5v1.8L12 19.6l-3.8 1v-1.8l2.1-1.5V13l-7.1 2.1v-1.9l7.1-3.8V4.8c0-1.3.7-2.3 1.7-2.3z",
  shield: "M12 3l8 3v6c0 5-3.5 8-8 9-4.5-1-8-4-8-9V6z",
  briefcase: "M3 7h18v13H3z M9 7V5h6v2",
  file: "M7 3h7l5 5v13H7z M14 3v5h5",
  user: "M12 8m-4 0a4 4 0 1 0 8 0a4 4 0 1 0 -8 0 M4 21c1.5-4 4.5-6 8-6s6.5 2 8 6",
  back: "M15 5l-7 7 7 7",
  check: "M5 12l5 5 9-10",
  download: "M12 4v11 M7 10l5 5 5-5 M5 20h14",
  share: "M12 4v12 M7 9l5-5 5 5 M5 14v6h14v-6",
  plus: "M12 5v14 M5 12h14",
  clock: "M12 12m-9 0a9 9 0 1 0 18 0a9 9 0 1 0 -18 0 M12 7v5l3 2",
  qr: "M4 4h6v6H4z M14 4h6v6h-6z M4 14h6v6H4z M14 14h2 M18 14h2v2 M14 18v2h6",
  expand: "M4 9V4h5 M15 4h5v5 M20 15v5h-5 M9 20H4v-5",
  close: "M6 6l12 12 M18 6L6 18",
  camera: "M4 8h3l2-3h6l2 3h3v11H4z M12 13.5m-3.5 0a3.5 3.5 0 1 0 7 0a3.5 3.5 0 1 0 -7 0",
  phone: "M8 2h8a2 2 0 0 1 2 2v16a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2z M11 18h2",
  globe: "M12 12m-9 0a9 9 0 1 0 18 0a9 9 0 1 0 -18 0 M3 12h18 M12 3c2.5 2.6 3.8 5.6 3.8 9s-1.3 6.4-3.8 9 M12 3c-2.5 2.6-3.8 5.6-3.8 9s1.3 6.4 3.8 9",
  sun: "M12 12m-4 0a4 4 0 1 0 8 0a4 4 0 1 0 -8 0 M12 2.5v2 M12 19.5v2 M4.6 4.6l1.4 1.4 M18 18l1.4 1.4 M2.5 12h2 M19.5 12h2 M4.6 19.4l1.4-1.4 M18 6l1.4-1.4",
  moon: "M20 14.5A8.5 8.5 0 1 1 9.5 4a6.8 6.8 0 0 0 10.5 10.5z",
};

export function Icon({ name, size = 22, strokeWidth = 1.8 }: { name: keyof typeof paths | string; size?: number; strokeWidth?: number }) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth={strokeWidth}
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      className={name === "back" ? "icon flip" : "icon"}
    >
      <path d={paths[name]} />
    </svg>
  );
}
