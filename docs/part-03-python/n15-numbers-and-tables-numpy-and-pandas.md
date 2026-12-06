---
id: "py-15"
title: "Python 15: Numbers and tables with numpy and pandas"
sidebar_label: "Python 15: numpy and pandas"
sidebar_position: 15
description: "Whole-array maths with numpy and table work with pandas: building, filtering, grouping, handling missing values, reading and writing CSV, applied to GPU metrics."
---

# Python 15: Numbers and tables with numpy and pandas

**Time:** about 75 minutes. **You need:** Python 14 and a venv with `pip install numpy pandas`. **You will build:** a small GPU metrics report.

Plain Python lists are fine for a few hundred items. Metrics, logs and training data run into millions. **numpy** and **pandas** are the standard tools for that, and every machine-learning library (PyTorch, TensorFlow, scikit-learn) builds on the same ideas. This chapter is a first, practical tour. It is not a data-science course.

(Output below comes from numpy 2.x and pandas 3.x. Slightly older versions print the same numbers, with small formatting differences.)

## 15.0 Install

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install numpy pandas
```

## 15.1 numpy: arrays

A numpy **array** looks like a list, but holds numbers of one type, packed tightly, and lets you do maths on **all of them at once** with no loop.

![A loop on the left versus one array expression on the right, with a mask example](./img/py15-numpy.svg)

*Figure 15.1. Write the maths once and numpy applies it to every item, quickly.*

```python
import numpy as np

temps = np.array([71.5, 83.0, 65.2, 93.1, 70.0])

print(temps)
print(temps * 2)
print(temps > 80)
print(temps[temps > 80])
print(round(float(temps.mean()), 2), temps.max(), temps.argmax())
print(round(float(np.percentile(temps, 90)), 2))
print(temps.shape, temps.dtype)
```

```text
[71.5 83.  65.2 93.1 70. ]
[143.  166.  130.4 186.2 140. ]
[False  True False  True False]
[83.  93.1]
76.56 93.1 3
89.06
(5,) float64
```

What each part does:

- `np.array([...])` turns a list into an array.
- `temps * 2` multiplies **every** item. In plain Python, `[1, 2] * 2` would repeat the list instead, so notice the difference.
- `temps > 80` gives an array of `True`/`False`, one per item. This is called a **mask**.
- `temps[temps > 80]` uses the mask as a filter: only the items where it is `True` are kept.
- `.mean()`, `.max()` give summary numbers. `.argmax()` gives the **position** of the maximum (index 3 is `93.1`).
- `np.percentile(temps, 90)` is the value below which 90 % of the data falls. Percentiles are how you describe latency and load.
- `.shape` is `(5,)`: one dimension with five items. `.dtype` is the item type: `float64` is a normal decimal number.

### Two dimensions

```python
import numpy as np

grid = np.array([[1, 2, 3], [4, 5, 6]])
print(grid.shape)
print(grid.sum(axis=0), grid.sum(axis=1))
print(grid[1, 2], grid[:, 0])
print(np.arange(0, 10, 3), np.zeros(3), np.linspace(0, 1, 5))
print([1, 2, 3] * 2, np.array([1, 2, 3]) * 2)
```

```text
(2, 3)
[5 7 9] [ 6 15]
6 [1 4]
[0 3 6 9] [0. 0. 0.] [0.   0.25 0.5  0.75 1.  ]
[1, 2, 3, 1, 2, 3] [2 4 6]
```

- `shape (2, 3)` means 2 rows and 3 columns. Think of `grid` as a table of numbers (and later, as a batch of data for a model).
- `axis=0` works **down the columns** (`[5 7 9]`). `axis=1` works **along the rows** (`[6 15]`).
- `grid[1, 2]` is row 1, column 2 (the value 6). `grid[:, 0]` is "all rows, column 0".
- `np.arange(start, stop, step)` is like `range`, but gives an array. `np.zeros(3)` makes zeros. `np.linspace(0, 1, 5)` gives 5 evenly spaced numbers from 0 to 1.

## 15.2 pandas: tables

A **DataFrame** is a table with named columns. It is like a spreadsheet you control with code.

![A small table with host, rack, temp and util columns and example operations](./img/py15-dataframe.svg)

*Figure 15.2. A DataFrame has named columns and a row index.*

To keep the example runnable, we read a CSV that lives inside the script as text. With a real file you would write `pd.read_csv("metrics.csv")`.

```python
import pandas as pd
from io import StringIO

csv = """host,rack,temp,util
gpu-01,R1,71.5,0.92
gpu-02,R1,83.0,0.97
gpu-03,R2,65.2,0.40
gpu-04,R2,93.1,0.99
gpu-05,R3,70.0,
"""

df = pd.read_csv(StringIO(csv))
print(df)
print(df.shape)
print(round(df["temp"].mean(), 2))
```

```text
     host rack  temp  util
0  gpu-01   R1  71.5  0.92
1  gpu-02   R1  83.0  0.97
2  gpu-03   R2  65.2  0.40
3  gpu-04   R2  93.1  0.99
4  gpu-05   R3  70.0   NaN
(5, 4)
76.56
```

- `read_csv` builds the table. It guesses each column's type. The empty last cell became `NaN` ("not a number"), pandas' marker for a **missing value**.
- `df.shape` is `(5, 4)`: 5 rows, 4 columns.
- `df["temp"]` selects one column. `.mean()` averages it. (`StringIO` just lets pandas read text as if it were a file.)

### Selecting and filtering

```python
import pandas as pd
from io import StringIO

df = pd.read_csv(StringIO("""host,rack,temp,util
gpu-01,R1,71.5,0.92
gpu-02,R1,83.0,0.97
gpu-03,R2,65.2,0.40
gpu-04,R2,93.1,0.99
gpu-05,R3,70.0,
"""))

print(df[df["temp"] > 80])
print(df[["host", "temp"]].head(2))
df["hot"] = df["temp"] > 80
print(df["hot"].sum())
print(df.sort_values("temp", ascending=False).head(2)["host"].tolist())
```

```text
     host rack  temp  util
1  gpu-02   R1  83.0  0.97
3  gpu-04   R2  93.1  0.99
     host  temp
0  gpu-01  71.5
1  gpu-02  83.0
2
['gpu-04', 'gpu-02']
```

- `df[df["temp"] > 80]` is a **mask on rows**, just like numpy: keep the rows where the test is `True`.
- `df[["host", "temp"]]` (double brackets) selects several columns. `.head(2)` keeps the first two rows.
- `df["hot"] = ...` creates a new column from a calculation.
- `.sum()` on `True`/`False` counts the `True` values, so `2` hosts are hot.
- `sort_values("temp", ascending=False)` sorts the table. `.tolist()` turns a column into a plain list.

### Missing values

```python
import pandas as pd
from io import StringIO

df = pd.read_csv(StringIO("""host,util
gpu-01,0.92
gpu-05,
"""))

print(df["util"].isna().sum())
df["util"] = df["util"].fillna(0)
print(df["util"].tolist())
```

```text
1
[0.92, 0.0]
```

`isna()` marks missing cells, so `.sum()` counts them. `fillna(0)` replaces them. Always decide deliberately what a missing value should mean. Zero, the average, or "drop this row" (`df.dropna()`) give different answers.

## 15.3 groupby: summarise by category

![Five rows split by rack, then averaged per rack](./img/py15-groupby.svg)

*Figure 15.3. `groupby` splits rows into groups, summarises each, and combines the answers.*

```python
import pandas as pd
from io import StringIO

df = pd.read_csv(StringIO("""host,rack,temp
gpu-01,R1,71.5
gpu-02,R1,83.0
gpu-03,R2,65.2
gpu-04,R2,93.1
gpu-05,R3,70.0
"""))

print(df.groupby("rack")["temp"].mean())
print(df.groupby("rack").agg(hosts=("host", "count"), max_temp=("temp", "max")))
```

```text
rack
R1    77.25
R2    79.15
R3    70.00
Name: temp, dtype: float64
      hosts  max_temp
rack                 
R1        2      83.0
R2        2      93.1
R3        1      70.0
```

- `groupby("rack")` splits by the values in the `rack` column. `["temp"].mean()` summarises each group.
- `.agg(name=(column, function), ...)` computes several named summaries in one go.

This is the same "count/summarise per category" idea you wrote with dicts in chapter 3, but for millions of rows with one line of code.

## 15.4 Writing results

```python
import pandas as pd

df = pd.DataFrame({"host": ["gpu-01", "gpu-02"], "temp": [71.5, 83.0]})
df.to_csv("out.csv", index=False)
print(open("out.csv").read().splitlines())
```

```text
['host,temp', 'gpu-01,71.5', 'gpu-02,83.0']
```

- `pd.DataFrame({...})` builds a table from a dict of columns.
- `index=False` stops pandas writing the row numbers as an extra column.
- Other writers: `to_json`, `to_excel`, `to_parquet`.

## 15.5 A word about PyTorch

PyTorch uses the same ideas with a **tensor** instead of an array. The example below needs `pip install torch`, so it is for reading:

```python
import torch

x = torch.tensor([71.5, 83.0, 65.2])
print(x * 2)
print(x.mean())
print(x.shape)
```

Everything you just learned about shapes, masks and `axis` carries over. Tensors can also live on a GPU (`x.to("cuda")`), which is why they matter for AI work. Infrastructure engineers meet tensors mainly when reading model code, checking memory use, and debugging shape errors.

## 15.6 Mini-project: GPU metrics report

```python
import pandas as pd
from io import StringIO

raw = """time,host,temp,util
10:00,gpu-01,70,0.90
10:00,gpu-02,82,0.95
10:05,gpu-01,74,0.93
10:05,gpu-02,91,0.99
10:10,gpu-01,72,0.91
10:10,gpu-02,93,0.99
"""

df = pd.read_csv(StringIO(raw))

per_host = df.groupby("host").agg(
    avg_temp=("temp", "mean"),
    max_temp=("temp", "max"),
    avg_util=("util", "mean"),
).round(2)
print(per_host)

hot_hosts = per_host[per_host["max_temp"] > 90].index.tolist()
print("hot hosts:", hot_hosts)

worst = df.loc[df["temp"].idxmax()]
print(f"worst reading: {worst['host']} at {worst['time']} = {worst['temp']}C")
```

```text
        avg_temp  max_temp  avg_util
host                                
gpu-01     72.00        74      0.91
gpu-02     88.67        93      0.98
hot hosts: ['gpu-02']
worst reading: gpu-02 at 10:10 = 93C
```

Line by line:

1. `read_csv` loads six rows of readings.
2. `groupby("host").agg(...)` gives three summaries per host. `.round(2)` rounds the table.
3. `per_host[per_host["max_temp"] > 90]` keeps only hosts whose maximum is above 90. `.index` holds the host names (the group labels become the index), so `.tolist()` gives a plain list.
4. `df["temp"].idxmax()` finds the **row label** of the hottest reading. `df.loc[label]` fetches that whole row, so we can print its host, time and temperature.

## 15.7 Common mistakes

| Mistake | What happens | Fix |
|---|---|---|
| Looping over rows in pandas | Very slow | Use column operations and `groupby`. |
| `df["a"] > 80 and df["b"] < 5` | `ValueError: truth value is ambiguous` | Use `&` with brackets: `(df["a"] > 80) & (df["b"] < 5)`. |
| Forgetting that `[1, 2] * 2` is a list | List repeats instead of doubling | Convert to `np.array`. |
| Ignoring `NaN` | Averages and sums look wrong | `isna()`, `fillna()`, `dropna()`. |
| Changing a slice and expecting the original to change | Warnings, no change | Assign back to the DataFrame, or use `.copy()`. |
| Mixed-type columns | Everything turns into text | Clean the data on loading (`dtype=`, `to_numeric`). |

## 15.8 Practice

1. Make `np.array([1, 2, 3, 4, 5, 6])` and print only the even numbers.
2. Reshape it into 2 rows and 3 columns with `.reshape(2, 3)` and print the sum of each column.
3. In the metrics DataFrame, print the number of readings per host.
4. In the metrics DataFrame, keep only rows where `temp > 80 and util > 0.95`.

<details>
<summary>Answers</summary>

1. ```python
   a = np.array([1, 2, 3, 4, 5, 6])
   print(a[a % 2 == 0])
   ```
   This prints `[2 4 6]`.
2. `print(a.reshape(2, 3).sum(axis=0))` prints `[5 7 9]`.
3. `print(df["host"].value_counts())` shows 3 for each host.
4. `df[(df["temp"] > 80) & (df["util"] > 0.95)]`. Use `&`, not `and`, and put each test in brackets.

</details>

## 15.9 Check yourself

1. What does `temps * 2` do for a numpy array and for a plain list?
2. What is a mask?
3. What does `axis=0` mean?
4. What does `NaN` represent, and how do you count it?
5. What does `groupby` do?
6. Why avoid `for` loops over DataFrame rows?

<details>
<summary>Answers</summary>

1. A numpy array multiplies each item by 2. A list is repeated twice.
2. An array of `True`/`False` used to select items or rows.
3. Work down the rows, producing one result per column.
4. A missing value. `df.isna().sum()` counts them per column.
5. It splits rows by the values in a column, summarises each group, and combines the answers.
6. They are slow. Column operations run in compiled code across all rows at once.

</details>

## 15.10 What you learned

- numpy arrays do maths on whole datasets with no loops. Masks filter. `axis` chooses rows or columns.
- pandas DataFrames are tables: select columns, filter rows, add columns, sort, summarise with `groupby`.
- Missing values are `NaN`. Decide how to treat them on purpose.
- `read_csv` and `to_csv` move data in and out.
- PyTorch tensors follow the same shapes-and-masks ideas.

**Next:** Python 16 combines everything into real tools and shows how to keep them healthy.
