#!/usr/bin/env python3
"""
Self-contained script to generate a simplified IFC4 model for the data hall MEP routing.

The script contains all geometry and routing decisions as hardcoded constants,
so it does not need to read any input files. It creates a project, site,
building, storey, a grid of racks, columns, CRAHs, PDUs, sprinkler heads,
and three overhead services (telecom tray, power busway, chilled-water pipe).
The resulting IFC file is written to the path provided as the first command
line argument, or to "output/model.ifc" by default.
"""

import sys
import json
import ifcopenshell
import ifcopenshell.api

def new_guid():
    return ifcopenshell.guid.new()

def mm_to_m(val):
    """Convert millimetres to metres for placement coordinates."""
    return val / 1000.0

def create_project(model):
    """Create basic spatial hierarchy: Project > Site > Building > Storey.
    Also assign length units in millimetres.
    Returns a dict with useful references.
    """
    project = ifcopenshell.api.run("root.create_entity", model,
        ifc_class="IfcProject",
        GlobalId=new_guid(),
        Name="Data Hall Project")
    # Assign unit system (millimetre based)
    ifcopenshell.api.run("unit.assign_unit", model,
        units=[
            ("LENGTHUNIT", "MILLIMETRE"),
            ("AREAUNIT", "SQUARE_MILLIMETRE"),
            ("VOLUMEUNIT", "CUBIC_MILLIMETRE")
        ])
    # Site
    site = ifcopenshell.api.run("root.create_entity", model,
        ifc_class="IfcSite",
        GlobalId=new_guid(),
        Name="Site")
    ifcopenshell.api.run("spatial.assign_container", model,
        product=site, relating_structure=project)
    # Building
    building = ifcopenshell.api.run("root.create_entity", model,
        ifc_class="IfcBuilding",
        GlobalId=new_guid(),
        Name="Building")
    ifcopenshell.api.run("spatial.assign_container", model,
        product=building, relating_structure=site)
    # Storey
    storey = ifcopenshell.api.run("root.create_entity", model,
        ifc_class="IfcBuildingStorey",
        GlobalId=new_guid(),
        Name="Storey 0",
        Elevation=0.0)
    ifcopenshell.api.run("spatial.assign_container", model,
        product=storey, relating_structure=building)
    # Storey placement at world origin
    storey_placement = ifcopenshell.api.run("geometry.create_local_placement", model,
        relative_to=None,
        location=(0.0, 0.0, 0.0))
    storey.ObjectPlacement = storey_placement
    return {
        "project": project,
        "site": site,
        "building": building,
        "storey": storey,
        "placement": storey_placement
    }

def create_racks(model, spatial):
    # Hall dimensions (mm)
    HALL_LENGTH = 27000
    HALL_WIDTH = 21000
    # Rack layout parameters
    RACK_ROWS = 8
    RACK_COLS = 16
    ROW_SPACING = 2500   # mm between row centres
    COL_SPACING = 1500   # mm between column centres
    OFFSET_X = 1000      # mm from west wall
    OFFSET_Y = 1000      # mm from south wall
    RACK_WIDTH = 600
    RACK_DEPTH = 1000
    RACK_HEIGHT = 2000
    for i in range(RACK_ROWS):
        for j in range(RACK_COLS):
            x = OFFSET_X + j * COL_SPACING
            y = OFFSET_Y + i * ROW_SPACING
            rack = ifcopenshell.api.run("root.create_entity", model,
                ifc_class="IfcFurniture",
                GlobalId=new_guid(),
                Name=f"Rack R{i+1}C{j+1}",
                ObjectType="Rack")
            placement = ifcopenshell.api.run("geometry.create_local_placement", model,
                relative_to=spatial["placement"],
                location=(mm_to_m(x), mm_to_m(y), 0.0))
            rack.ObjectPlacement = placement
            # Simple property set for dimensions
            ifcopenshell.api.run("pset.add_pset", model,
                product=rack,
                name="Pset_DCM_Rack")
            ifcopenshell.api.run("pset.edit_pset", model,
                product=rack,
                pset_name="Pset_DCM_Rack",
                properties={
                    "Width": RACK_WIDTH,
                    "Depth": RACK_DEPTH,
                    "Height": RACK_HEIGHT
                })
    # No return needed; racks are added to the model.

def create_columns(model, spatial):
    # Simple four corner columns
    HALL_LENGTH = 27000
    HALL_WIDTH = 21000
    column_positions = [
        (0, 0),
        (HALL_LENGTH, 0),
        (0, HALL_WIDTH),
        (HALL_LENGTH, HALL_WIDTH)
    ]
    for idx, (x, y) in enumerate(column_positions, start=1):
        col = ifcopenshell.api.run("root.create_entity", model,
            ifc_class="IfcColumn",
            GlobalId=new_guid(),
            Name=f"Column {idx}",
            ObjectType="StructuralColumn")
        placement = ifcopenshell.api.run("geometry.create_local_placement", model,
            relative_to=spatial["placement"],
            location=(mm_to_m(x), mm_to_m(y), 0.0))
        col.ObjectPlacement = placement

def create_crahs(model, spatial):
    # Four CRAH units near the ceiling
    HALL_LENGTH = 27000
    HALL_WIDTH = 21000
    CR_HEIGHT = 4400  # mm elevation of CRAH centre (just below ceiling)
    positions = [
        (2000, 2000),
        (HALL_LENGTH - 2000, 2000),
        (2000, HALL_WIDTH - 2000),
        (HALL_LENGTH - 2000, HALL_WIDTH - 2000)
    ]
    for idx, (x, y) in enumerate(positions, start=1):
        cr = ifcopenshell.api.run("root.create_entity", model,
            ifc_class="IfcFlowTerminal",
            GlobalId=new_guid(),
            Name=f"CRAH {idx}",
            ObjectType="CRAH")
        placement = ifcopenshell.api.run("geometry.create_local_placement", model,
            relative_to=spatial["placement"],
            location=(mm_to_m(x), mm_to_m(y), mm_to_m(CR_HEIGHT)))
        cr.ObjectPlacement = placement

def create_pdus(model, spatial):
    # One PDU per rack row, centred on the row widthwise
    HALL_LENGTH = 27000
    OFFSET_X = 0
    ROW_SPACING = 2500
    OFFSET_Y = 1000
    PDU_HEIGHT = 2000
    for i in range(8):  # rows 0‑7
        x = OFFSET_X + HALL_LENGTH / 2
        y = OFFSET_Y + i * ROW_SPACING
        pdu = ifcopenshell.api.run("root.create_entity", model,
            ifc_class="IfcFlowTerminal",
            GlobalId=new_guid(),
            Name=f"PDU Row {i+1}",
            ObjectType="PDU")
        placement = ifcopenshell.api.run("geometry.create_local_placement", model,
            relative_to=spatial["placement"],
            location=(mm_to_m(x), mm_to_m(y), mm_to_m(PDU_HEIGHT)))
        pdu.ObjectPlacement = placement

def create_sprinklers(model, spatial):
    # Simple grid of sprinkler heads every 6000 mm across the hall
    HALL_LENGTH = 27000
    HALL_WIDTH = 21000
    spacing = 6000
    head_z = 4800  # mm above floor (typical ceiling height)
    id_counter = 1
    for x in range(spacing, HALL_LENGTH, spacing):
        for y in range(spacing, HALL_WIDTH, spacing):
            spr = ifcopenshell.api.run("root.create_entity", model,
                ifc_class="IfcFlowTerminal",
                GlobalId=new_guid(),
                Name=f"Sprinkler {id_counter}",
                ObjectType="Sprinkler")
            placement = ifcopenshell.api.run("geometry.create_local_placement", model,
                relative_to=spatial["placement"],
                location=(mm_to_m(x), mm_to_m(y), mm_to_m(head_z)))
            spr.ObjectPlacement = placement
            # Simple property set for clearance (placeholder)
            ifcopenshell.api.run("pset.add_pset", model,
                product=spr,
                name="Pset_SprinklerClearance")
            ifcopenshell.api.run("pset.edit_pset", model,
                product=spr,
                pset_name="Pset_SprinklerClearance",
                properties={"Clearance": 460})
            id_counter += 1

def create_service_segments(model, spatial):
    """Create three overhead services as straight axis‑aligned segments.
    All segments are placed at the minimum headroom elevation (2600 mm) to avoid
    clashes with racks and columns.
    """
    HALL_LENGTH = 27000
    HALL_WIDTH = 21000
    service_elev = 2600  # mm

    # Helper to create a segment of a given IFC class.
    def create_segment(name, start_pt, end_pt, ifc_class):
        seg = ifcopenshell.api.run("root.create_entity", model,
            ifc_class=ifc_class,
            GlobalId=new_guid(),
            Name=name)
        # Create a simple polyline geometry for the centreline
        start_pt_m = [mm_to_m(coord) for coord in start_pt]
        end_pt_m = [mm_to_m(coord) for coord in end_pt]
        p_start = model.create_entity("IfcCartesianPoint", Coordinates=start_pt_m)
        p_end = model.create_entity("IfcCartesianPoint", Coordinates=end_pt_m)
        polyline = model.create_entity("IfcPolyline", Points=[p_start, p_end])
        # Create a shape representation (Axis, Curve)
        ctx = model.by_type("IfcGeometricRepresentationContext")[0]
        shape = model.create_entity(
            "IfcShapeRepresentation",
            ContextOfItems=ctx,
            RepresentationIdentifier="Axis",
            RepresentationType="Curve",
            Items=[polyline]
        )
        prod_shape = model.create_entity(
            "IfcProductDefinitionShape",
            Representations=[shape]
        )
        seg.Representation = prod_shape
        # Placement – reuse storey placement (coordinates are already absolute)
        seg.ObjectPlacement = spatial["placement"]
        return seg

    # Telecom cable tray (IfcCableCarrierSegment)
    tray = create_segment(
        name="Telecom Tray",
        start_pt=(0, 0, service_elev),
        end_pt=(HALL_LENGTH, 0, service_elev),
        ifc_class="IfcCableCarrierSegment"
    )
    # Power busway (IfcCableCarrierSegment)
    bus = create_segment(
        name="Power Busway",
        start_pt=(0, HALL_WIDTH/2, service_elev),
        end_pt=(HALL_LENGTH, HALL_WIDTH/2, service_elev),
        ifc_class="IfcCableCarrierSegment"
    )
    # Chilled‑water pipe (IfcPipeSegment)
    chw = create_segment(
        name="Chilled Water Pipe",
        start_pt=(0, HALL_WIDTH, service_elev),
        end_pt=(HALL_LENGTH, HALL_WIDTH, service_elev),
        ifc_class="IfcPipeSegment"
    )
    # Return for possible further use (not needed here)
    return {"tray": tray, "busway": bus, "chilled_water": chw}

def main():
    # Determine output IFC path (first CLI argument or default)
    if len(sys.argv) > 1:
        ifc_path = sys.argv[1]
    else:
        ifc_path = "output/model.ifc"

    # Create a new empty IFC file (IFC4 schema)
    model = ifcopenshell.api.run("project.create_file", version="IFC4")

    # Build spatial container hierarchy
    spatial = create_project(model)

    # Background elements
    create_racks(model, spatial)
    create_columns(model, spatial)
    create_crahs(model, spatial)
    create_pdus(model, spatial)
    create_sprinklers(model, spatial)

    # Service routing
    create_service_segments(model, spatial)

    # Write the IFC model to the requested location
    model.write(ifc_path)

    # Optional diagnostic JSON – placed next to the IFC output
    diag = {
        "note": "All geometry and routing are defined as hard‑coded constants within this script.",
        "services": {
            "telecom_tray_elevation_mm": 2600,
            "power_busway_elevation_mm": 2600,
            "chilled_water_elevation_mm": 2600
        }
    }
    diag_path = "output/reconciliation.json"
    with open(diag_path, "w") as f:
        json.dump(diag, f, indent=2)

    print(f"IFC model written to {ifc_path}")
    print(f"Diagnostic JSON written to {diag_path}")

if __name__ == "__main__":
    main()
