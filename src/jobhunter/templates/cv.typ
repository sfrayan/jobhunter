// Modèle à deux colonnes, sans photo : colonne grise (nom, coordonnées, compétences, langues) et colonne principale.
// Tout est du vrai texte, écrit colonne gauche puis colonne droite : les logiciels de tri (ATS) le lisent dans cet ordre.
// Vérifié avec pdftotext et pypdf : chaque date reste collée à son emploi.
#let d = json(bytes(sys.inputs.data))
#set document(title: "CV " + d.nom, author: d.nom)
#let side = 6.3cm   // largeur du texte de la colonne grise
#let margin = 1cm
#let gap = 1.3cm    // entre les deux colonnes ; la colonne grise en couvre la moitié
#set page(paper: "a4", margin: (left: margin, right: 1.4cm, y: 1.3cm),
  background: place(top + left, rect(width: margin + side + gap / 2, height: 100%, fill: luma(244))))
#set text(font: ("Arial", "Liberation Sans", "Calibri"), size: 9.5pt, lang: "fr", fill: luma(25))
#set par(leading: 0.55em)
#let grey = luma(95)
#let rule = line(length: 100%, stroke: 1.3pt + luma(25))

#let sidehead(t) = block(above: 1.5em, below: 0.75em, width: 100%, {
  align(center, text(size: 12.5pt, upper(t)))
  v(-0.45em)
  rule
})
#let mainhead(t) = block(above: 1.6em, below: 0.9em, width: 100%, {
  text(size: 13pt, upper(t))
  v(-0.45em)
  rule
})

#let detail(t) = {
  let lines = t.split("\n").map(l => l.trim()).filter(l => l != "")
  for l in lines.filter(l => not l.starts-with("- ")) { block(above: 0.35em, below: 0.35em, l) }
  let bullets = lines.filter(l => l.starts-with("- "))
  if bullets.len() > 0 { text(fill: grey, list(spacing: 0.5em, indent: 0pt, ..bullets.map(l => l.slice(2)))) }
}

#let coords = d.at("coordonnees", default: d.contact.split(" | "))

#grid(columns: (side, 1fr), column-gutter: gap,
  // Colonne grise
  {
    v(0.6cm)
    align(center, text(size: 19pt, upper(d.nom)))
    v(-0.35em)
    rule
    v(0.15em)
    align(center, text(size: 10.5pt, d.titre))
    v(0.4em)
    sidehead("Profil")
    for c in coords { block(above: 0.5em, below: 0.5em, c) }
    for s in d.sections.filter(s => s.compact) {
      sidehead(s.titre)
      for i in s.items {
        block(above: 0.55em, below: 0.55em, breakable: false)[
          • #i.label#if i.dates != "" [ (#i.dates)]
          #if i.detail != "" { block(above: 0.4em, inset: (left: 0.75em), text(fill: grey, size: 8.8pt, i.detail)) }
        ]
      }
    }
  },
  // Colonne principale
  {
    v(0.6cm)
    if d.at("cles", default: ()).len() > 0 {
      text(fill: grey)[Compétences clés pour ce poste : #d.cles.join(", ").]
    }
    for s in d.sections.filter(s => not s.compact) {
      mainhead(s.titre)
      for i in s.items {
        // Dates sous l'intitulé, pas dans une colonne à part : sinon les ATS les lisent séparées de l'emploi.
        block(below: 1.15em, breakable: false, {
          text(weight: "bold", upper(i.label))
          if i.dates != "" { block(above: 0.35em, below: 0.4em, text(fill: grey, size: 9pt, i.dates)) }
          if i.detail != "" { detail(i.detail) }
        })
      }
    }
  },
)
