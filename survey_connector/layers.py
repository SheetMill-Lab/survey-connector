"""Puts the finished files into the QGIS project, in groups and with simple styles."""
from qgis.core import (QgsCategorizedSymbolRenderer, QgsColorRampShader, QgsFillSymbol, QgsLineSymbol, QgsMarkerSymbol,
                       QgsProject, QgsRasterBandStats, QgsRasterLayer, QgsRasterShader, QgsRendererCategory,
                       QgsSingleBandPseudoColorRenderer, QgsSingleSymbolRenderer, QgsStyle, QgsVectorLayer)

HIDDEN = {'route_points', 'pipe_points', 'track_points', 'five_point', 'pipe_tracker'}
LINES = {'routes': ('#D62728', '0.5'), 'pipe': ('#134F8C', '0.8'), 'digitized_lines': ('#E07B00', '0.4'), 'track': ('#7A8CA3', '0.3')}
POINTS = {'route_points': '#D62728', 'pipe_points': '#134F8C', 'five_point': '#1B6EC2', 'pipe_tracker': '#8FBCE8', 'track_points': '#7A8CA3'}
FLAG_COLOURS = {'left outer': '#E0524D', 'left inner': '#F2A09D', 'right inner': '#8CCB8C', 'right outer': '#3C9A3C', 'cover': '#D9C93A'}


def _style(layer, name):
    if name in LINES:
        colour, width = LINES[name]
        layer.setRenderer(QgsSingleSymbolRenderer(QgsLineSymbol.createSimple({'color': colour, 'width': width})))
    elif name in POINTS:
        layer.setRenderer(QgsSingleSymbolRenderer(QgsMarkerSymbol.createSimple(
            {'color': POINTS[name], 'outline_style': 'no', 'size': '1.4'})))
    elif name == 'chart_frames':
        layer.setRenderer(QgsSingleSymbolRenderer(QgsFillSymbol.createSimple(
            {'style': 'no', 'outline_color': '#134F8C', 'outline_width': '0.4'})))
    elif name == 'seabed_flags':
        layer.setRenderer(QgsCategorizedSymbolRenderer('flag', [
            QgsRendererCategory(f, QgsLineSymbol.createSimple({'color': c, 'width': '0.4'}), f) for f, c in FLAG_COLOURS.items()]))


def _style_terrain(layer):
    p = layer.dataProvider()
    stats = p.bandStatistics(1, QgsRasterBandStats.Min | QgsRasterBandStats.Max, layer.extent(), 250000)
    ramp = QgsStyle.defaultStyle().colorRamp('Viridis')
    if ramp is None or stats.minimumValue >= stats.maximumValue:
        return
    f = QgsColorRampShader(stats.minimumValue, stats.maximumValue, ramp, QgsColorRampShader.Interpolated)
    f.classifyColorRamp(8)
    shader = QgsRasterShader()
    shader.setRasterShaderFunction(f)
    r = QgsSingleBandPseudoColorRenderer(p, 1, shader)
    r.setClassificationMin(stats.minimumValue)
    r.setClassificationMax(stats.maximumValue)
    layer.setRenderer(r)


def _vector(m):
    return QgsVectorLayer('%s|layername=%s' % (m.path.as_posix(), m.layer), m.title, 'ogr')


def _store_styles(made):
    """Styles go into the GeoPackage before its layers are opened for the project, which then take them from there."""
    for m in made:
        if m.layer:
            layer = _vector(m)
            if layer.isValid():
                _style(layer, m.layer)
                layer.saveStyleToDatabase(m.layer, '', True, '')
            del layer


def add(result, title, project=None):
    """Returns the added layers and what could not be opened."""
    project = project or QgsProject.instance()
    empty = not project.mapLayers()
    _store_styles(result.made)
    group = project.layerTreeRoot().insertGroup(0, title)
    order = ['Route', 'Pipe', 'Pipe tracker', 'Vehicle track', 'Charts', 'Terrain']
    groups, layers, bad = {}, [], []
    for m in sorted(result.made, key=lambda m: order.index(m.group)):
        if m.layer:
            layer = _vector(m)
        else:
            layer = QgsRasterLayer(m.path.as_posix(), m.title)
        if not layer.isValid():
            bad.append(m.title)
            continue
        if m.layer:
            _style(layer, m.layer)
        else:
            _style_terrain(layer)
            layer.saveDefaultStyle()
        if empty and layer.crs().isValid():
            project.setCrs(layer.crs())
            empty = False
        project.addMapLayer(layer, False)
        if m.group not in groups:
            groups[m.group] = group.addGroup(m.group)
        node = groups[m.group].addLayer(layer)
        node.setExpanded(False)
        node.setItemVisibilityChecked(m.layer not in HIDDEN and m.style not in ('terrain_count', 'terrain_min', 'terrain_max'))
        layers.append(layer)
    return layers, bad
