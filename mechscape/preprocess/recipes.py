"""Typed, non-executable force-curve recipes and JPK recipe discovery."""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any, Literal
from zipfile import ZipFile

from pydantic import BaseModel, ConfigDict, Field, model_validator

OPERATIONS = {
    "source": ([], "raw"), "calibrate": (["raw"], "calibrated"),
    "baseline": (["calibrated"], "calibrated"), "contact": (["calibrated"], "contact"),
    "elasticity": (["contact"], "result"), "exponential": (["calibrated", "contact"], "result"),
    "joint_elasticity": (["calibrated"], "fitted_contact"),
    "modulation": (["contact", "fitted_contact"], "result"), "adhesion": (["calibrated", "contact"], "result"),
    "results": (["result", "fitted_contact"], "results"), "unsupported": ([], "unsupported"),
}


class Parameters(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    jpk: dict[str, str] = Field(default_factory=dict)


class CalibrationParameters(Parameters):
    spring_constant: float | None = Field(None, gt=0)
    deflection_sensitivity: float | None = Field(None, gt=0)


class RangeParameters(Parameters):
    range_type: Literal["percentage", "absolute"] = "percentage"
    range_min: float | None = 0.0
    range_max: float | None = 1.0

    @model_validator(mode="after")
    def valid_range(self):
        if self.range_type == "percentage" and (self.range_min is None or self.range_max is None or not 0 <= self.range_min < self.range_max <= 1):
            raise ValueError("Fractional range must satisfy 0 <= start < end <= 1")
        if self.range_min is not None and self.range_max is not None and self.range_min >= self.range_max:
            raise ValueError("Range start must be less than end")
        return self


class ContactParameters(Parameters):
    n_sigma: float = Field(3.0, gt=0)


class GeometryParameters(RangeParameters):
    geometry: Literal["sphere", "cone", "flat", "triangular-pyramid", "quadratic-pyramid"] = "sphere"
    tip_parameter: float = Field(1e-5, gt=0)
    poisson_ratio: float = Field(0.5, ge=0, le=0.5)


class JointElasticityParameters(GeometryParameters):
    min_contact_samples: int = Field(20, ge=5)
    max_modulus_pa: float = Field(1e9, gt=0)
    max_relative_modulus_se: float = Field(1.0, gt=0)
    min_signal_snr: float = Field(3.0, gt=0)


class PauseQualityParameters(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    max_relative_tau_se: float = Field(1.0, gt=0)
    min_signal_snr: float = Field(3.0, gt=0)


class PauseFitOptions(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    tau_min_s: float | None = Field(None, gt=0)
    tau_max_s: float | None = Field(None, gt=0)
    beta_min: float = Field(0.05, gt=0, le=1)
    beta_max: float = Field(1.0, gt=0, le=1)
    alpha_min: float = Field(0.05, gt=0)
    alpha_max: float = Field(2.0, gt=0)
    power_time_reference_s: float | None = Field(None, gt=0)

    @model_validator(mode="after")
    def valid_bounds(self):
        if self.tau_min_s is not None and self.tau_max_s is not None and self.tau_min_s >= self.tau_max_s:
            raise ValueError("Minimum time constant must be less than maximum")
        if self.beta_min >= self.beta_max or self.alpha_min >= self.alpha_max:
            raise ValueError("Minimum exponent must be less than maximum")
        return self


class ExponentialParameters(RangeParameters):
    channel: Literal["force", "height"] = "force"
    accept_increase: bool = True
    pause_mode: Literal["constant_force", "constant_height"] | None = None
    allow_unknown_mode: bool = False
    quality: PauseQualityParameters | None = None
    fit_model: Literal["single_exponential", "double_exponential", "stretched_exponential", "power_law"] = "single_exponential"
    fit_options: PauseFitOptions | None = None

    @model_validator(mode="after")
    def valid_response(self):
        if self.pause_mode == "constant_force" and self.channel != "height":
            raise ValueError("Constant-force creep requires a height response")
        if self.pause_mode == "constant_height" and self.channel != "force":
            raise ValueError("Constant-height relaxation requires a force response")
        if self.allow_unknown_mode and self.pause_mode is None:
            raise ValueError("Declare a pause control mode before overriding unknown metadata")
        if self.fit_model == "single_exponential" and self.fit_options is not None:
            raise ValueError("Additional fit options apply only to multi-model pause fits")
        if self.fit_model != "single_exponential":
            self.quality = self.quality or PauseQualityParameters()
            self.fit_options = self.fit_options or PauseFitOptions()
        return self


class ModulationParameters(GeometryParameters):
    phase_offset_deg: float = Field(0.0, ge=-180, le=180)
    detrend_degree: int = Field(1, ge=0, le=2)


class RecipeNode(BaseModel):
    id: str = Field(pattern=r"^[a-zA-Z0-9_-]+$")
    operation: str
    label: str
    parameters: dict[str, Any] = Field(default_factory=dict)
    segment: Literal["extend", "pause", "modulation", "retract", "all"] = "all"
    ordinal: int | None = Field(None, ge=0)
    position: dict[str, float] = Field(default_factory=lambda: {"x": 0, "y": 0})

    @model_validator(mode="after")
    def validated_parameters(self):
        schema = {"calibrate": CalibrationParameters, "baseline": RangeParameters, "contact": ContactParameters,
                  "elasticity": GeometryParameters, "joint_elasticity": JointElasticityParameters, "exponential": ExponentialParameters,
                  "modulation": ModulationParameters, "adhesion": RangeParameters}.get(self.operation, Parameters)
        parsed = schema.model_validate(self.parameters)
        self.parameters = parsed.model_dump()
        if self.operation == "exponential":
            if parsed.fit_model != "single_exponential" and self.segment != "pause":
                raise ValueError("Additional response models require pause segments")
            if parsed.fit_model == "single_exponential":
                self.parameters.pop("fit_model")
                self.parameters.pop("fit_options")
            if parsed.quality is None:
                self.parameters.pop("quality")
            if parsed.pause_mode is None:
                self.parameters.pop("pause_mode")
            if not parsed.allow_unknown_mode:
                self.parameters.pop("allow_unknown_mode")
            if parsed.pause_mode is not None and self.segment != "pause":
                raise ValueError("Control-mode-specific fits require pause segments")
            if parsed.allow_unknown_mode and self.ordinal is None:
                raise ValueError("Select one pause occurrence before overriding unknown metadata")
        # Null endpoints mean an unbounded absolute range and must survive serialization.
        if self.operation in {"baseline", "elasticity", "joint_elasticity", "exponential", "modulation", "adhesion"}:
            if parsed.range_type == "absolute":
                self.parameters.update(range_min=parsed.range_min, range_max=parsed.range_max)
        return self


class RecipeEdge(BaseModel):
    source: str
    target: str


class PreprocessRecipe(BaseModel):
    schema_version: Literal["1.0"] = "1.0"
    name: str = "Force-curve workflow"
    engine_version: Literal["1.0.0", "1.1.0", "1.2.0", "1.3.0"] = "1.1.0"
    target: Literal["native", "jpk"] = "native"
    source_hash: str = ""
    nodes: list[RecipeNode]
    edges: list[RecipeEdge]
    vendor_properties: dict[str, str] = Field(default_factory=dict)

    @model_validator(mode="after")
    def valid_graph(self):
        if not 2 <= len(self.nodes) <= 80:
            raise ValueError("A recipe needs 2 to 80 nodes")
        by_id = {node.id: node for node in self.nodes}
        if len(by_id) != len(self.nodes):
            raise ValueError("Node IDs must be unique")
        sources = [node for node in self.nodes if node.operation == "source"]
        outputs = [node for node in self.nodes if node.operation == "results"]
        if len(sources) != 1 or len(outputs) != 1:
            raise ValueError("A recipe needs exactly one source and one results node")
        incoming = {key: [] for key in by_id}
        seen = set()
        for edge in self.edges:
            if edge.source not in by_id or edge.target not in by_id:
                raise ValueError("An edge references an unknown node")
            if (edge.source, edge.target) in seen:
                raise ValueError("Duplicate connection")
            seen.add((edge.source, edge.target))
            incoming[edge.target].append(edge.source)
            target = by_id[edge.target].operation
            source = by_id[edge.source].operation
            if target != "unsupported" and source != "unsupported":
                if target not in OPERATIONS or source not in OPERATIONS:
                    raise ValueError("Unknown operation")
                if OPERATIONS[source][1] not in OPERATIONS[target][0]:
                    raise ValueError(f"Incompatible connection: {source} -> {target}")
        for node in self.nodes:
            if node.parameters.get("fit_model", "single_exponential") != "single_exponential" and self.engine_version != "1.3.0":
                raise ValueError("Additional pause models require engine 1.3.0")
            if self.engine_version not in {"1.2.0", "1.3.0"} and (node.operation == "joint_elasticity" or node.parameters.get("quality")):
                raise ValueError("Joint fitting and fit-quality checks require engine 1.2.0")
            if self.engine_version == "1.0.0" and node.parameters.get("pause_mode"):
                raise ValueError("Control-mode-specific pause fits require engine 1.1.0")
            if node.operation not in OPERATIONS:
                raise ValueError(f"Unknown operation: {node.operation}")
            expected = 0 if node.operation == "source" else 1
            if node.operation == "results":
                if not incoming[node.id]:
                    raise ValueError("Connect at least one analysis to Results")
            elif len(incoming[node.id]) != expected:
                raise ValueError(f"{node.label} needs {expected} input connection(s)")
        remaining = set(by_id)
        visited = set()
        while remaining:
            ready = {key for key in remaining if set(incoming[key]) <= visited}
            if not ready:
                raise ValueError("Recipe contains a cycle")
            visited.update(ready)
            remaining.difference_update(ready)
        ancestors = {outputs[0].id}
        while True:
            expanded = ancestors | {parent for key in ancestors for parent in incoming[key]}
            if expanded == ancestors:
                break
            ancestors = expanded
        if ancestors != set(by_id):
            raise ValueError("Every node must contribute to Results")
        return self

    def fingerprint(self) -> str:
        payload = self.model_dump(exclude={"name"})
        for node in payload["nodes"]:
            node.pop("position", None)
            node.pop("label", None)
        return hashlib.sha256(json.dumps(payload, sort_keys=True, allow_nan=False).encode()).hexdigest()


def native_recipe(engine_version: Literal["1.1.0", "1.2.0", "1.3.0"] = "1.1.0") -> PreprocessRecipe:
    nodes = [
        RecipeNode(id="source", operation="source", label="Raw curves", position={"x": 0, "y": 150}),
        RecipeNode(id="calibrate", operation="calibrate", label="Calibration", position={"x": 210, "y": 150}),
        RecipeNode(id="baseline", operation="baseline", label="Linear baseline", segment="extend", ordinal=0,
                   parameters={"range_min": 0.0, "range_max": 0.15}, position={"x": 420, "y": 150}),
        RecipeNode(id="contact", operation="contact", label="Contact point", segment="extend", ordinal=0,
                   parameters={"n_sigma": 3.0}, position={"x": 630, "y": 150}),
    ]
    specs = [("elasticity", "elasticity", "Elasticity", "extend", 0),
             ("creep", "exponential", "Constant-force creep", "pause", None),
             ("relaxation", "exponential", "Constant-height relaxation", "pause", None),
             ("modulation", "modulation", "Frequency sweep", "modulation", None),
             ("adhesion", "adhesion", "Adhesion", "retract", None)]
    for index, (node_id, operation, label, segment, ordinal) in enumerate(specs):
        parameters = {"geometry": "sphere", "tip_parameter": 10e-6, "poisson_ratio": 0.5} if operation in {"elasticity", "modulation"} else {}
        if operation == "exponential":
            parameters.update(channel="height" if node_id == "creep" else "force",
                              pause_mode="constant_force" if node_id == "creep" else "constant_height")
        if operation == "modulation":
            parameters.update(range_min=0.1, range_max=0.9, phase_offset_deg=0.0, detrend_degree=1)
        nodes.append(RecipeNode(id=node_id, operation=operation, label=label, segment=segment, ordinal=ordinal,
                                parameters=parameters, position={"x": 850, "y": index * 130}))
    nodes.append(RecipeNode(id="results", operation="results", label="Results + QC", position={"x": 1070, "y": 150}))
    edges = [RecipeEdge(source=a, target=b) for a, b in [("source", "calibrate"), ("calibrate", "baseline"), ("baseline", "contact")]]
    edges += [RecipeEdge(source="baseline" if operation == "exponential" else "contact", target=node_id) for node_id, operation, *_ in specs]
    edges += [RecipeEdge(source=node_id, target="results") for node_id, *_ in specs]
    if engine_version in {"1.2.0", "1.3.0"}:
        nodes = [node for node in nodes if node.id != "contact"]
        for node in nodes:
            if node.id == "elasticity":
                node.operation = "joint_elasticity"
                node.label = "Joint elasticity + contact"
                node.position = {"x": 630, "y": 150}
            if node.operation == "exponential":
                node.parameters["quality"] = PauseQualityParameters().model_dump()
        edges = [edge for edge in edges if edge.target != "contact"]
        for edge in edges:
            if edge.source == "contact":
                edge.source = "elasticity" if edge.target == "modulation" else "baseline"
    name = "MechScape multi-model workflow" if engine_version == "1.3.0" else "MechScape joint-fit workflow" if engine_version == "1.2.0" else "MechScape force-curve workflow"
    return PreprocessRecipe(name=name,
                            engine_version=engine_version, nodes=nodes, edges=edges)


def properties(payload: bytes) -> dict[str, str]:
    """Read Java properties including continuations and escaped separators."""
    text = payload.decode("iso-8859-1")
    text = re.sub(r"\\\r?\n\s*", "", text)
    result = {}
    for line in text.splitlines():
        if not line.strip() or line.lstrip().startswith(("#", "!")):
            continue
        match = re.match(r"\s*((?:\\.|[^=:])+?)\s*[=:]\s*(.*)$", line)
        if match:
            def unescape(value):
                value = re.sub(r"\\u([0-9a-fA-F]{4})", lambda m: chr(int(m[1], 16)), value)
                return re.sub(r"\\(.)", lambda m: {"t": "\t", "n": "\n", "r": "\r"}.get(m[1], m[1]), value)
            result[unescape(match[1])] = unescape(match[2])
    return result


def import_jpk_recipe(path: str | Path) -> PreprocessRecipe:
    source = Path(path)
    if source.stat().st_size > 8 * 1024 * 1024:
        raise ValueError("Recipe package exceeds 8 MB")
    with ZipFile(source) as archive:
        info = archive.getinfo("header.properties")
        if info.file_size > 1024 * 1024:
            raise ValueError("Recipe metadata exceeds 1 MB")
        props = properties(archive.read(info))
    if props.get("jpk-data-file") != "process-force-scan":
        raise ValueError("Expected a JPK force processing recipe")
    count = int(props.get("operations.count", 0))
    if not 1 <= count <= 60:
        raise ValueError("Invalid JPK operation count")
    template = native_recipe()
    nodes = [template.nodes[0]]
    edges = []
    current = "source"
    contact = ""
    results = []
    mapping = {"recalibrate": "calibrate", "baseline-tilt": "baseline", "contact-point": "contact",
               "elasticity-fit": "elasticity", "exponential-fit": "exponential", "microrheology": "modulation", "adhesion": "adhesion"}
    for index in range(count):
        prefix = f"operation.{index}."
        raw = {key[len(prefix):]: value for key, value in props.items() if key.startswith(prefix)}
        operation = mapping.get(raw.get("type", "").removeprefix("operation-"), "unsupported")
        fancy = next((value for key, value in raw.items() if key.endswith(".fancy-name")), "")
        match = re.search(r"(Extend|Pause|Modulation|Retract) \((\d+)\)", fancy)
        segment, ordinal = (match[1].lower(), int(match[2]) - 1) if match else ("all", None)
        params: dict[str, Any] = {"jpk": raw}
        if operation in {"baseline", "elasticity", "exponential", "modulation", "adhesion"} and "fit-range.range.min" in raw:
            params["range_type"] = raw.get("fit-range.type", "percentage")
            for key in ("min", "max"):
                value = float(raw[f"fit-range.range.{key}"])
                params[f"range_{key}"] = value if abs(value) != float("inf") else None
        if operation in {"elasticity", "modulation"}:
            geometry = raw.get("contact-model.type", raw.get("tip-shape", "sphere"))
            parameter = raw.get("radius") if operation == "elasticity" and geometry in {"sphere", "flat"} else None
            params.update(geometry=geometry,
                          tip_parameter=float(parameter or raw.get("semi-angle-to-face", raw.get("tip-shape-parameter", "1e-5"))),
                          poisson_ratio=float(raw.get("poisson-ratio", "0.5")))
        if operation == "exponential":
            params["channel"] = "height" if raw.get("y-channel") == "smoothedMeasuredHeight" else "force"
            params["accept_increase"] = raw.get("accept-increase") == "true"
        node_id = f"jpk_{index}"
        node = RecipeNode(id=node_id, operation=operation, label=f"{index + 1}. {operation.title()}", segment=segment,
                          ordinal=ordinal, parameters=params, position={"x": (index % 4) * 240 + 210, "y": (index // 4) * 150})
        nodes.append(node)
        if operation in {"calibrate", "baseline", "contact", "unsupported"}:
            edges.append(RecipeEdge(source=current, target=node_id))
            current = node_id
            if operation == "contact":
                contact = node_id
            if operation == "unsupported":
                results.append(node_id)
        else:
            edges.append(RecipeEdge(source=contact or current, target=node_id))
            results.append(node_id)
    nodes.append(RecipeNode(id="results", operation="results", label="Results + QC", position={"x": 1200, "y": 150}))
    edges.extend(RecipeEdge(source=item, target="results") for item in results or [current])
    branches = [node for node in nodes if node.id in results]
    center = max(150, (len(branches) - 1) * 60)
    trunk = [node for node in nodes if node.operation in {"source", "calibrate", "baseline", "contact"}]
    for index, node in enumerate(trunk):
        node.position = {"x": index * 210, "y": center}
    for index, node in enumerate(branches):
        node.position = {"x": len(trunk) * 210, "y": index * 120}
    nodes[-1].position = {"x": (len(trunk) + 1) * 210, "y": center}
    return PreprocessRecipe(name=source.name.removesuffix(".zip").removesuffix(".jpk-proc-force"), target="jpk",
                            source_hash=hashlib.sha256(source.read_bytes()).hexdigest(), nodes=nodes, edges=edges, vendor_properties=props)


def recipe_issues(recipe: PreprocessRecipe) -> list[str]:
    issues = []
    for node in recipe.nodes:
        for key, value in node.parameters.items():
            if isinstance(value, (float, int)) and not __import__("math").isfinite(value):
                issues.append(f"{node.label}: {key} must be finite")
        if node.operation == "unsupported":
            issues.append(f"{node.label}: unsupported vendor operation")
        if node.operation in {"elasticity", "joint_elasticity", "modulation"}:
            if node.parameters.get("geometry", "sphere") not in {"sphere", "cone", "flat"}:
                issues.append(f"{node.label}: {node.parameters['geometry']} is not numerically verified")
            if float(node.parameters.get("tip_parameter", 1e-5)) <= 0:
                issues.append(f"{node.label}: tip parameter must be positive")
            if not 0 <= float(node.parameters.get("poisson_ratio", 0.5)) <= 0.5:
                issues.append(f"{node.label}: Poisson ratio must be between 0 and 0.5")
        if node.parameters.get("range_type", "percentage") == "percentage":
            low, high = node.parameters.get("range_min", 0), node.parameters.get("range_max", 1)
            if low is None or high is None or not 0 <= low < high <= 1:
                issues.append(f"{node.label}: range must satisfy 0 <= start < end <= 1")
        for key in ("spring_constant", "deflection_sensitivity"):
            if node.parameters.get(key) is not None and float(node.parameters[key]) <= 0:
                issues.append(f"{node.label}: {key} must be positive")
        if node.operation == "contact" and float(node.parameters.get("n_sigma", 3)) <= 0:
            issues.append(f"{node.label}: noise threshold must be positive")
    if recipe.target == "jpk":
        issues.append("JPK numerical equivalence has not been certified for this engine version")
    return issues
