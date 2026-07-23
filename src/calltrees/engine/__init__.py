"""The analysis engine: everything between raw records and a finished forest.

Reads in pipeline order:

    models.py     domain types (Call, TreeNode, TreeParams, FieldMap)
    errors.py     the exception family
    parsing.py    raw records -> Calls, counting rejects
    config.py     resolved configuration (SourceConfig, AppConfig)
    sources/      where calls come from: local file, remote HTTP, rate limiting
    factory.py    AppConfig -> the right CallSource
    linking.py    the temporal rule -- the analytical core
    builder.py    breadth-first tree expansion
    metrics.py    summary statistics over a result
    sampledata.py the synthetic dataset used by tests and for trying things

Standard library only. The service (api/, jobs/, builds/, registry/) imports
from here; nothing here imports from the service.
"""
