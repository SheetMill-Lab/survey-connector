def classFactory(iface):
    from .plugin import SurveyConnector
    return SurveyConnector(iface)
