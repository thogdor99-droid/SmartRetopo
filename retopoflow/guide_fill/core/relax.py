def relax(surface, samples, u, v, strength, pinned):
    stride = u + 1
    result = list(samples)
    for y in range(v+1):
        for x in range(u+1):
            i = y*stride+x
            if i in pinned:
                continue
            neighbors = []
            if x > 0:
                neighbors.append(i-1)
            if x < u:
                neighbors.append(i+1)
            if y > 0:
                neighbors.append(i-stride)
            if y < v:
                neighbors.append(i+stride)
            result[i] = relax_sample(surface, samples, i, neighbors, strength)
    return result


def relax_sample(surface, samples, i, neighbors, strength):
    p, n = samples[i]
    delta = sum((samples[j][0]-p for j in neighbors), p*0) / len(neighbors)
    return surface.nearest(p + strength*(delta-n*delta.dot(n)))


def relax_quads(surface, samples, faces, strength, pinned):
    neighbors = [set() for _ in samples]
    for face in faces:
        for a, b in zip(face, face[1:] + face[:1]):
            neighbors[a].add(b)
            neighbors[b].add(a)
    return [relax_sample(surface, samples, i, adjacent, strength)
            if adjacent and i not in pinned else samples[i]
            for i, adjacent in enumerate(neighbors)]
