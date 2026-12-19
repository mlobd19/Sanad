/** QR code dessiné à partir de sa grille (GET /api/attestations/<id>/qr, marge blanche de 4 carrés comprise) :
 *  carrés --qr-ink sur fond --qr-paper (blanc), jamais inversé, aucun logo au centre. Écran de contrôle seulement ;
 *  la carte du contrat, le PDF et la vérification publique gardent le QR noir sur blanc. */
export function QrCode({ rows, label, className = "qr qr-grid" }: { rows: string[]; label: string; className?: string }) {
  const size = rows.length;
  let d = "";
  rows.forEach((row, y) => {
    for (let x = 0; x < row.length; x++) {
      if (row[x] !== "1") continue;
      let run = 1; // carrés foncés voisins sur la ligne : un seul rectangle (tracé plus léger)
      while (row[x + run] === "1") run++;
      d += `M${x} ${y}h${run}v1h-${run}z`;
      x += run - 1;
    }
  });
  return (
    <svg className={className} viewBox={`0 0 ${size} ${size}`} role="img" aria-label={label} shapeRendering="crispEdges">
      <rect width={size} height={size} fill="var(--qr-paper)" />
      <path d={d} fill="var(--qr-ink)" />
    </svg>
  );
}
