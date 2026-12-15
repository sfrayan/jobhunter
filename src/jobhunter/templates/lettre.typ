#let d = json(bytes(sys.inputs.data))
#set document(title: "Lettre de motivation " + d.nom, author: d.nom)
#set page(paper: "a4", margin: (x: 2.4cm, y: 2.2cm))
#set text(font: ("Calibri", "Libertinus Serif"), size: 11pt, lang: "fr")
#set par(justify: true, leading: 0.7em, spacing: 1.2em)
#text(weight: "bold", size: 13pt, d.nom) \
#d.contact
#v(1.2em)
#if d.entreprise != "" [À l'attention du service recrutement, #d.entreprise]
#v(0.6em)
*Objet : #d.objet*
#v(0.6em)
Madame, Monsieur,

#for p in d.paragraphes [#p #parbreak()]
Je reste à votre disposition pour un entretien.

Je vous prie d'agréer, Madame, Monsieur, l'expression de mes salutations distinguées.

#v(1em)
#d.nom
