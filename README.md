# The Physics Behind the Second Quantum Revolution

*From Newton’s Falling Body to Quantum Light and Qubits*  

Marcin Płodzień

Website: https://quantummechanicsbook.github.io/

Quantum mechanics was created in the first decades of the twentieth century, when classical physics could not explain how hot bodies radiate, why atoms are stable or how light releases electrons from a metal. The new theory explained these observations and predicted phenomena nobody had yet seen, such as tunneling, stimulated emission and the energy bands of solids. Its consequences, the first quantum revolution, shaped the century. The transistor and the computer, the laser, the atomic clocks of satellite navigation and magnetic resonance imaging all rest on the quantum nature of light and matter, which they use through the properties of materials and of large ensembles of atoms.

The same physics, together with the experimental techniques it made possible, has since given control over single quantum systems. Atoms, ions, photons and superconducting circuits can now be trapped, cooled and addressed one by one. Their quantum states can be generated, manipulated, stored and teleported, and their coherence and entanglement can be controlled. These abilities are the building blocks of the second quantum revolution, which is turning quantum simulation, computation, metrology and communication into technologies.

This book is a route from classical physics to the physics of these technologies, for interested readers who want to understand them. It begins with the simplest model of physics, a point mass moving with constant velocity, follows the path of the twentieth century through mechanics, fields, statistical physics and the experiments that classical physics could not explain, and arrives at many-particle quantum systems, qubits and entanglement, open quantum systems and quantized light interacting with atoms. A prologue tells how experiment, theory, mathematics and computation drove one another along the way. The book is written for students of mathematics and computer science and for everyone who studies alone without a course in quantum mechanics, so every derivation is written out, every chapter closes with exercises and their full solutions, and Python notebooks let the reader compute what the equations predict.

The book is distributed as a PDF. The website links the full book, the cover, a PDF of the
prologue and of every chapter, an A4 version with two pages per sheet for printing at home,
a two-volume edition with covers and bookbinder notes for printing as a book, and the companion
notebooks, one by one, as a ZIP per chapter and as one ZIP of all notebooks. The PDFs and the ZIPs are
attached to the [GitHub releases](https://github.com/quantummechanicsbook/quantummechanicsbook.github.io/releases) of this repository.

## Notebooks

The notebooks are in `notebooks/ChapNN/`, grouped by the first chapter that uses them. A
notebook used by several chapters is stored once and keeps the number of the first chapter
that uses it. The file `06_1_<title>.ipynb` is Notebook 6.1 of the book and
`06_S_exercises.ipynb` is Notebook 6.S, the solutions of the exercises of Chapter 6.

Each notebook can be opened in Google Colab from the website. To run the notebooks on a
computer (CPU only), install the dependencies and start JupyterLab from the top folder of the
repository or of the extracted ZIP:

```
python -m pip install -r requirements.txt
jupyter lab
```

The notebooks save their figures to `notebooks/figures/`.

## Rebuilding the website

`make_site.py` writes `index.html`, `cover.webp`, `references.bib`, `requirements.txt`,
`CITATION.cff` and the notebook folders from the book sources, which it only reads. It expects
the book folder next to this repository (`../book_version_1`, or `--book PATH`) and needs
Python 3 with Pillow, poppler-utils and Ghostscript.

```
python make_site.py --preview        # local preview, open index.html from disk
python make_site.py --release v1.0   # links to the assets of release v1.0
python check_links.py                # every local link of index.html resolves
```

Both modes write the release assets into `preview_downloads/` (not in git), namely the full
PDF, the A4 print version, the two-volume print edition with covers and bookbinder notes, the
prologue PDF, one PDF per chapter, the cover as PDF and PNG, one notebook ZIP per chapter and
the ZIP of all notebooks. For a release, run
`--release vX.Y`, commit, create the release `vX.Y` on GitHub and upload every file of
`preview_downloads/` to it. Do not commit a preview build of `index.html`.

## License

The book (text, figures, PDF files) is licensed under CC BY-NC-SA 4.0,
https://creativecommons.org/licenses/by-nc-sa/4.0/. Commercial rights are reserved by the author.
The notebooks and code are licensed under the MIT License. See `LICENSE`.

Author: Marcin Płodzień, https://marcinplodzien.github.io/
