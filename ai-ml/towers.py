from pyspark.ml.clustering import KMeans
from pyspark.ml.feature import VectorAssembler
from pyspark.sql import functions as F


def find_unusual_towers(health):
    # Spark needs both measurements in a single features column.
    data = health.withColumn("weakness", -F.col("avg_signal"))
    data = data.fillna({"weakness": 85.0})
    assembler = VectorAssembler(inputCols=["drop_pct", "weakness"], outputCol="features")
    data = assembler.transform(data)

    # KMeans splits towers into two groups. Compare their average drop rates.
    model = KMeans(k=2, seed=42).fit(data)
    centers = model.clusterCenters()
    worst = 0
    if len(centers) == 2 and centers[1][0] > centers[0][0]:
        worst = 1

    results = model.transform(data)
    problem = (F.col("prediction") == worst) & (F.col("drop_pct") >= 10)
    results = results.withColumn("anomaly", problem)
    return results.drop("features", "weakness")
