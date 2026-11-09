"""One routing policy shared by inference and CPU candidate audits."""
from .extended_metrics import InsufficientEvidence


def propose_all(question,views,tables,rulebook,calendar,readme=''):
    from .general_metrics import propose as general
    from .extended_metrics import propose as extended
    from .operational_metrics import propose as operational
    from .sales_composition import propose as sales
    rejections=[]
    for label,fn in (('general',general),('extended',extended),('operational',operational),('sales',sales)):
        try:
            candidate=fn(question,views,tables,rulebook,calendar,readme) if label!='extended' else fn(question,views,tables,rulebook,calendar)
            if candidate is not None:return candidate,rejections
        except (InsufficientEvidence,ValueError,KeyError,TypeError) as exc:
            rejections.append({'route':label,'reason':str(exc)})
    return None,rejections
