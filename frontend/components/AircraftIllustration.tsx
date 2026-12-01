import { useId } from "react";

// Avion de ligne de profil, nez à droite, posé sur son train : même repère que les véhicules
// (VehicleIllustration : viewBox 0 0 240 112, sol à y = 104), même gris métallisé, mêmes vitres, même contour.
// Dessin original et générique : aucune compagnie, aucune livrée, aucun modèle d'avion reconnaissable.
const FUSELAGE = "M16 46 L210 46 Q226 47 229 58 Q227 70 208 71 L58 71 Q34 70 16 52 Z";
const FIN = "M20 47 L10 15 Q9 10 15 10 L25 10 Q30 10 33 14 L64 47 Z";
const STABILIZER = "M18 54 L52 55 Q55 57 52 59 L22 59 Q17 58 18 54 Z";
const WING = "M152 63 L106 63 L74 90 Q72 93 76 93 L91 93 Q95 93 97 90 Z";
const ENGINE = "M116 73 L146 73 Q154 73 154 80 Q154 87 146 87 L116 87 Q110 80 116 73 Z";
const INTAKE = "M150 74.5 Q155 80 150 85.5";
const PYLON = "M126 73 L132 66 L140 66 L138 73 Z";
const COCKPIT = "M205 50 L215 50 Q221 51 224 56 L207 56 Z";
const DOOR = "M190 49 L197 49 L197 66 L190 66 Z";
const SHINE = "M26 50 Q120 48 214 49";
// Hublots de la cabine, en ligne.
const WINDOWS = Array.from({ length: 12 }, (_, i) => 74 + i * 9.5);
// Train d'atterrissage : avant (sous le nez) et principal (sous l'aile).
const GEAR = [{ x: 196, top: 71, wheels: [196] }, { x: 112, top: 70, wheels: [106, 118] }];

const OUTLINE = "#2e363b";

/**
 * Illustration d'un voyage (carrousel des contrats de l'accueil), dans le style de VehicleIllustration :
 * avion gris métallisé, hublots teintés, ombre au sol. Décorative par défaut ; `label` pour l'annoncer.
 */
export function AircraftIllustration({ width = 120, label }: { width?: number; label?: string }) {
  const id = useId().replace(/:/g, "");
  const metal = `plane-metal-${id}`;
  const glass = `plane-glass-${id}`;
  const rim = `plane-rim-${id}`;
  return (
    <svg
      className="vehicle-illustration"
      width={width}
      height={(width * 112) / 240}
      viewBox="0 0 240 112"
      role={label ? "img" : undefined}
      aria-label={label}
      aria-hidden={label ? undefined : true}
      focusable="false"
    >
      <defs>
        <linearGradient id={metal} x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" stopColor="#f2f4f5" />
          <stop offset="0.35" stopColor="#c9cfd3" />
          <stop offset="0.55" stopColor="#9aa3a9" />
          <stop offset="0.72" stopColor="#b7bec3" />
          <stop offset="1" stopColor="#7d868c" />
        </linearGradient>
        <linearGradient id={glass} x1="0" y1="0" x2="1" y2="1">
          <stop offset="0" stopColor="#52606a" />
          <stop offset="0.6" stopColor="#7a8790" />
          <stop offset="1" stopColor="#a9b3ba" />
        </linearGradient>
        <radialGradient id={rim} cx="0.4" cy="0.35" r="0.7">
          <stop offset="0" stopColor="#eef0f1" />
          <stop offset="1" stopColor="#8e979d" />
        </radialGradient>
      </defs>
      <ellipse cx="120" cy="105" rx="108" ry="4" fill="#000" opacity="0.16" />
      {/* Halo clair : le contour reste lisible sur fond sombre (quasi invisible sur fond clair). */}
      <g fill="none" stroke="#fff" strokeWidth="5" strokeLinejoin="round" opacity="0.35">
        <path d={FIN} />
        <path d={FUSELAGE} />
        <path d={WING} />
        <path d={ENGINE} />
      </g>
      {/* Train d'atterrissage, derrière le fuselage et l'aile. */}
      {GEAR.map((g) => (
        <g key={g.x}>
          <path d={`M${g.x} ${g.top} L${g.x} 96`} stroke={OUTLINE} strokeWidth="3" strokeLinecap="round" />
          {g.wheels.map((x) => (
            <g key={x}>
              <circle cx={x} cy="98" r="6" fill="#2b3236" stroke={OUTLINE} strokeWidth="1.6" />
              <circle cx={x} cy="98" r="2.6" fill={`url(#${rim})`} />
            </g>
          ))}
        </g>
      ))}
      <path d={FIN} fill={`url(#${metal})`} stroke={OUTLINE} strokeWidth="2.2" strokeLinejoin="round" />
      <path d={FUSELAGE} fill={`url(#${metal})`} stroke={OUTLINE} strokeWidth="2.2" strokeLinejoin="round" />
      <path d={STABILIZER} fill={`url(#${metal})`} stroke={OUTLINE} strokeWidth="1.6" strokeLinejoin="round" />
      <path d={COCKPIT} fill={`url(#${glass})`} stroke={OUTLINE} strokeWidth="1.6" strokeLinejoin="round" />
      {WINDOWS.map((x) => (
        <rect key={x} x={x} y="51.5" width="4.6" height="6" rx="2.3" fill={`url(#${glass})`} stroke={OUTLINE} strokeWidth="0.9" />
      ))}
      <path d={DOOR} fill="none" stroke={OUTLINE} strokeWidth="1.2" strokeLinejoin="round" opacity="0.55" />
      <path d={SHINE} fill="none" stroke="#fff" strokeWidth="2.6" strokeLinecap="round" opacity="0.7" />
      <path d={WING} fill={`url(#${metal})`} stroke={OUTLINE} strokeWidth="2.2" strokeLinejoin="round" />
      <path d={PYLON} fill={`url(#${metal})`} stroke={OUTLINE} strokeWidth="1.4" strokeLinejoin="round" />
      <path d={ENGINE} fill={`url(#${metal})`} stroke={OUTLINE} strokeWidth="2" strokeLinejoin="round" />
      <path d={INTAKE} fill="#2b3236" stroke={OUTLINE} strokeWidth="1.6" strokeLinecap="round" />
    </svg>
  );
}
