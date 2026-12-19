#!/usr/bin/env python3
import sys
import ifcopenshell
import numpy as np

# Constants (mm)
HALL_LENGTH_MM = 27000
HALL_WIDTH_MM = 24000
GRID_SPACING_MM = 7200
GRID_OFFSET_MM = 150
COLUMN_WIDTH_MM = 300
COLUMN_DEPTH_MM = 300
COLUMN_HEIGHT_MM = 3000  # includes required headroom

def mm_to_m(val):
    return val / 1000.0

def create_local_placement(model, relative_placement, location, rotation_deg=0.0):
    x, y, z = location
    x_m = mm_to_m(x)
    y_m = mm_to_m(y)
    z_m = mm_to_m(z)
    # axis direction (Z) and reference direction (rotation about Z)
    axis = model.create_entity("IfcDirection", (0.0, 0.0, 1.0))
    ref = model.create_entity(
        "IfcDirection",
        (np.cos(np.radians(rotation_deg)), np.sin(np.radians(rotation_deg)), 0.0),
    )
    point = model.create_entity("IfcCartesianPoint", (x_m, y_m, z_m))
    placement = model.create_entity("IfcAxis2Placement3D", point, axis, ref)
    return model.create_entity("IfcLocalPlacement", relative_placement, placement)

def create_column(model, x, y):
    # Geometry: rectangle extruded solid for column
    rect = model.create_entity(
        "IfcRectangleProfileDef", ProfileType="AREA", XDim=COLUMN_WIDTH_MM, YDim=COLUMN_DEPTH_MM
    )
    dir_z = model.create_entity("IfcDirection", (0.0, 0.0, 1.0))
    # Profile positioned at origin; column will be moved by its local placement
    profile_placement = model.create_entity(
        "IfcAxis2Placement3D",
        model.create_entity("IfcCartesianPoint", (0.0, 0.0, 0.0)),
        model.create_entity("IfcDirection", (0.0, 0.0, 1.0)),
        model.create_entity("IfcDirection", (1.0, 0.0, 0.0)),
    )
    extrude = model.create_entity(
        "IfcExtrudedAreaSolid",
        SweptArea=rect,
        Depth=COLUMN_HEIGHT_MM,
        ExtrudedDirection=dir_z,
        Position=profile_placement,
    )
    # Geometric representation context (model space)
    context = model.create_entity(
        "IfcGeometricRepresentationContext",
        ContextIdentifier='Model',
        ContextType='Model',
        CoordinateSpaceDimension=3,
        Precision=0.0001,
        WorldCoordinateSystem=model.create_entity(
            "IfcAxis2Placement3D",
            model.create_entity("IfcCartesianPoint", (0.0, 0.0, 0.0)),
            model.create_entity("IfcDirection", (0.0, 0.0, 1.0)),
            model.create_entity("IfcDirection", (1.0, 0.0, 0.0)),
        ),
    )
    body = model.create_entity(
        "IfcShapeRepresentation",
        ContextOfItems=context,
        RepresentationIdentifier='Body',
        RepresentationType='SweptSolid',
        Items=[extrude],
    )
    prod_def = model.create_entity("IfcProductDefinitionShape", Representations=[body])
    placement = create_local_placement(model, None, (x, y, 0), rotation_deg=0.0)
    column = model.create_entity(
        "IfcColumn",
        GlobalId=ifcopenshell.guid(),
        Name=f'Column_{int(x)}_{int(y)}',
        ObjectPlacement=placement,
        Representation=prod_def,
        ObjectType='Column',
    )
    # Simple property set for column height
    prop = model.create_entity(
        "IfcPropertySingleValue",
        Name="Height",
        NominalValue=model.create_entity("IfcLengthMeasure", COLUMN_HEIGHT_MM),
        Unit=None,
    )
    pset = model.create_entity(
        "IfcPropertySet",
        GlobalId=ifcopenshell.guid(),
        Name="Pset_DCM_Column",
        HasProperties=[prop],
    )
    model.create_entity(
        "IfcRelDefinesByProperties",
        GlobalId=ifcopenshell.guid(),
        RelatingPropertyDefinition=pset,
        RelatedObjects=[column],
    )
    return column

def main():
    model = ifcopenshell.file(schema='IFC4')
    # Project
    project = model.create_entity(
        "IfcProject", GlobalId=ifcopenshell.guid(), Name="Data Hall"
    )
    # Length unit in millimetres (SI unit METRE with MILLI prefix)
    si_unit = model.create_entity(
        "IfcSIUnit", UnitType="LENGTHUNIT", Name="METRE", Prefix="MILLI"
    )
    unit_assign = model.create_entity("IfcUnitAssignment", Units=[si_unit])
    project.UnitsInContext = unit_assign
    # Site, Building, Storey hierarchy
    site = model.create_entity("IfcSite", GlobalId=ifcopenshell.guid(), Name="Site")
    building = model.create_entity("IfcBuilding", GlobalId=ifcopenshell.guid(), Name="Building")
    storey = model.create_entity("IfcBuildingStorey", GlobalId=ifcopenshell.guid(), Name="Storey")
    model.create_entity(
        "IfcRelAggregates",
        GlobalId=ifcopenshell.guid(),
        RelatingObject=project,
        RelatedObjects=[site],
    )
    model.create_entity(
        "IfcRelAggregates",
        GlobalId=ifcopenshell.guid(),
        RelatingObject=site,
        RelatedObjects=[building],
    )
    model.create_entity(
        "IfcRelAggregates",
        GlobalId=ifcopenshell.guid(),
        RelatingObject=building,
        RelatedObjects=[storey],
    )
    # Create structural columns on the grid (16 columns total)
    columns = []
    x = GRID_OFFSET_MM
    while x <= HALL_LENGTH_MM:
        y = GRID_OFFSET_MM
        while y <= HALL_WIDTH_MM:
            col = create_column(model, x, y)
            columns.append(col)
            y += GRID_SPACING_MM
        x += GRID_SPACING_MM
    # Relate columns to the storey
    model.create_entity(
        "IfcRelContainedInSpatialStructure",
        GlobalId=ifcopenshell.guid(),
        RelatingStructure=storey,
        RelatedElements=columns,
    )
    # Write IFC file
    output_path = sys.argv[1] if len(sys.argv) > 1 else "/output/model.ifc"
    model.write(output_path)
    # Validate against EXPRESS rules (will raise AssertionError on failure)
    model.validate(express_rules=True)

if __name__ == "__main__":
    main()
