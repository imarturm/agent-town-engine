"""Does a little shrinking help a line that is fitted to very few points? Needs nothing but Python:   python examples/regression.py"""
import pathlib, random, sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from model_experiments.program import compare


def fit(seed, ridge, points=6):
    """The error on new points of a line fitted to a few noisy ones."""
    r = random.Random(seed); draw = lambda n: [(x, 2 * x + r.gauss(0, 3)) for x in (r.uniform(-1, 1) for _ in range(n))]
    seen, new = draw(points), draw(500); slope = sum(x * y for x, y in seen) / (sum(x * x for x, _ in seen) + ridge)
    return {"error": sum((y - slope * x) ** 2 for x, y in new) / len(new), "slope": slope}


if __name__ == "__main__":
    print(compare(fit, {"plain": {"ridge": 0}, "shrunk": {"ridge": 2}}, seeds=60, main="error", question="Does shrinking help a line fitted to six points?",
                  prediction="Yes, a little: with so few points and so much noise the plain line follows the noise.", log=None))
