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
            p, n = samples[i]
            delta = sum((samples[j][0]-p for j in neighbors), p*0) / len(neighbors)
            result[i] = surface.nearest(p + strength*(delta-n*delta.dot(n)))
    return result
