def classFactory(iface):
    from .plugin import GroundwaterSimPlugin
    return GroundwaterSimPlugin(iface)
