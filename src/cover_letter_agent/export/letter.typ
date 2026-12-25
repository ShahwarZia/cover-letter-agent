// How the letter looks: A4, close to DIN 5008, in normal flow, so that a long address
// only moves the rest down.
// All data comes in as JSON. So no text of an ad or a model is ever run as code.
#let d = json(bytes(sys.inputs.letter))
#let lines(texts) = texts.join(linebreak())

#set document(title: d.subject.at(0), author: d.contact.name)
#set page(paper: "a4", margin: (left: 25mm, right: 20mm, top: 20mm, bottom: 18mm))
// No ligatures: job portals read the text by machine, and "ft" as one sign can go wrong.
#set text(font: "Source Sans 3", size: 11pt, lang: "de", hyphenate: false, ligatures: false)
#set par(leading: 0.72em, spacing: 1.6em)

#grid(
  columns: (1fr, auto),
  align: (left + bottom, right + bottom),
  text(size: 17pt, weight: "bold", d.contact.name),
  text(size: 9.5pt)[#d.contact.street · #d.contact.city \ #d.contact.email · #d.contact.phone],
)
#v(-1.5mm)
#line(length: 100%, stroke: 0.6pt + luma(140))
#v(11mm)
#block(width: 95mm, lines(d.recipient))
#v(9mm)
#align(right, d.date)
#v(2mm)
#block(below: 1.9em, {
  text(weight: "bold", d.subject.at(0))
  for line in d.subject.slice(1) { linebreak(); text(size: 10pt, line) }
})
#for paragraph in d.paragraphs { par(lines(paragraph)) }
#if d.signature == none { v(9mm) } else { image(d.signature, height: 13mm) }
#d.contact.name
