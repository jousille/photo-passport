"""Create virtual albums from face embeddings without writing inferred names."""
import json


def albums(rows):
    if not rows:
        return []
    import numpy as np
    # One fixed representative per automatic cluster. Manual examples come first.
    rows.sort(key=lambda row:(not bool(row[4]),row[0]))
    matrix = np.empty((len(rows),len(rows[0][3])//4), dtype='<f4')
    owners = []
    groups = []
    labels = {}
    for face,photo,box,blob,name,separate in rows:
        vector = np.frombuffer(blob,dtype='<f4')
        label = name.casefold()
        group = labels.get(label) if name else None
        if not name and not separate and owners:
            scores = np.einsum('ij,j->i',matrix[:len(owners)],vector)
            # Two different faces in a single photo cannot be an automatic match.
            for i in np.flatnonzero(scores >= .55)[::-1]:
                if photo in owners[i]['photos']:
                    scores[i] = -1
            best = scores.argmax()
            if scores[best] >= .55:
                group = owners[best]
        if group is None:
            group = dict(name=name,anchor=face,photos=set(),members=[])
            groups.append(group)
            if name:
                labels[label] = group
        if not separate and (name or not group['members']):
            matrix[len(owners)] = vector
            owners.append(group)
        group['photos'].add(photo)
        group['members'].append(dict(id=face,photo=photo,box=json.loads(box),
                                     name=name,separate=bool(separate)))
    for group in groups:
        group['count'] = len(group.pop('photos'))
    return sorted(groups,key=lambda g:(not bool(g['name']),-g['count'],g['anchor']))
