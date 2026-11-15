# ADR 0001: One engine, multiple adapters

**Status:** Accepted for 0.2.0.

**Context:** Desktop and programmable workflows need equivalent science,
compatible projects, and reproducible provenance. Some models and execution
state were owned by the web server; readers depended on checkout-relative paths.

**Decision:** Use one repository and installable Python distribution, explicit
module boundaries, a documented SDK, and temporary feature branches. Package
existing scientific backends and keep Napari optional. Use application services
for validation, coordinated writes, execution, and provenance.

**Consequences:** Scientific fixes reach both interfaces. Recipes reference
explicitly registered functions without carrying code. Desktop plugins retain
their separate containment boundary. Compatibility imports and existing data
formats ease migration without silently changing numerical algorithms.
