"""Local T1 display registration in scanner RAS mm, never an EEG inverse."""
import base64
import numpy as np
from scipy.ndimage import gaussian_filter, map_coordinates
from scipy.optimize import minimize
from scipy.spatial.transform import Rotation


def decode(grid):
    shape = np.array(grid.shape)
    raw = base64.b64decode(grid.data, validate=True)
    affine = np.array(grid.affine, float)
    if (shape.min() < 20 or shape.max() > 112 or len(raw) != shape.prod()
            or affine.shape != (4, 4) or not np.isfinite(affine).all()
            or not np.array_equal(affine[3], [0, 0, 0, 1])):
        raise ValueError("体积尺寸或方向无效")
    sizes = np.linalg.norm(affine[:3, :3], axis=0)
    if (sizes.min() < .3 or sizes.max() > 7 or (sizes*shape).min() < 100
            or (sizes*shape).max() > 500 or abs(np.linalg.det(affine[:3,:3])) < .9*sizes.prod()):
        raise ValueError("需要方向明确、覆盖全脑的毫米级 T1")
    image = np.frombuffer(raw, np.uint8).reshape(shape, order="F").astype(float)
    if image.std() < 3:
        raise ValueError("影像缺少有效对比度")
    return image, affine


def fit_display(template, native, *, check_cancelled=lambda: None):
    fixed, fa = decode(template)
    moving, ma = decode(native)
    inv = np.linalg.inv(ma)
    center = ma[:3,:3] @ ((np.array(moving.shape)-1)/2) + ma[:3,3]
    mask = fixed > np.percentile(fixed, 99)*.18
    vox = np.argwhere(mask)
    if len(vox) < 8000:
        raise ValueError("模板覆盖不足")
    rng = np.random.default_rng(301)
    rng.shuffle(vox)
    xyz = vox @ fa[:3,:3].T + fa[:3,3]
    origin = xyz.mean(0)
    if np.linalg.norm(origin-center) > 180:
        raise ValueError("扫描中心偏移过大，请核查影像方向")
    # Translation, Euler rotation and positive axis scales; no reflection.
    def matrix(p):
        out = np.eye(4)
        out[:3,:3] = Rotation.from_euler("xyz", p[3:6], degrees=True).as_matrix() @ np.diag(p[6:])
        out[:3,3] = center + p[:3] - out[:3,:3] @ origin
        return out

    def correlation(points, values, volume, transform):
        t = inv @ transform
        coords = points @ t[:3,:3].T + t[:3,3]
        samples = map_coordinates(volume, coords.T, order=1, mode="constant")
        x = values-values.mean()
        y = samples-samples.mean()
        return float(np.sum(x*y)/max(1e-8, np.sqrt(np.sum(x*x)*np.sum(y*y))))

    p = np.r_[np.zeros(6), np.ones(3)]
    for sigma, count in [(1.4, 2400), (.45, 7000)]:
        volume = gaussian_filter(moving, sigma)
        values = gaussian_filter(fixed, sigma)[tuple(vox[:count].T)]

        def cost(q):
            check_cancelled()
            return -correlation(xyz[:count], values, volume, matrix(q)) + .4*np.sum((q[6:]-1)**2)

        if sigma > 1:
            starts = [np.r_[0,y,z,angle,0,0,1,1,1] for y in (-15,0,15)
                      for z in (-15,0,15,30,45) for angle in (-12,0,12)]
            p = min(starts, key=cost)
        p = minimize(cost, p, method="Powell", bounds=[(-60,60)]*3 + [(-30,30)]*3 + [(.8,1.2)]*3,
                     options={"maxiter": 10, "xtol": .001, "ftol": .0002}).x
    transform = matrix(p)
    check = xyz[7000:30000]
    vals = fixed[tuple(vox[7000:30000].T)]
    score = correlation(check, vals, moving, transform)
    mirror = check.copy()
    mirror[:,0] *= -1
    flipped = correlation(mirror, vals, moving, transform)
    coords = check @ (inv @ transform)[:3,:3].T + (inv @ transform)[:3,3]
    coverage = np.mean(np.all((coords >= 0) & (coords <= np.array(moving.shape)-1), axis=1))
    if (not np.isfinite(score) or score < .48 or coverage < .985 or flipped >= score
            or np.any(abs(p[6:]-1) > .195) or np.any(abs(p[3:6]) > 29)):
        raise ValueError("T1 配准相似度、左右方向或覆盖检查未通过，未定位")
    return transform.tolist(), score, float(coverage)
