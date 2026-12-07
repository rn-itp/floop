# Vendored files

- `mermaid.min.js`: mermaid 12.3.0, MIT licence (https://github.com/mermaid-js/mermaid),
  copy in `mermaid.LICENSE`.
  Source: https://cdn.jsdelivr.net/npm/mermaid@12.3.0/dist/mermaid.min.js
  sha256 `336df803d87a38b70a01e736e666c8f7601d2ce42f5e47c8fafe5d721074b9a3`.
  Inlined into the pages that `floop graph --open` and the TUI's `g` key write, so nothing is
  loaded from the network.
