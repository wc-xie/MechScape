Python API
==========

The SDK, shared models, and errors are supported public interfaces.

.. doctest::

   >>> from mechscape import Pipeline
   >>> from mechscape.models import ObservationQuery
   >>> Pipeline("Review").document.name
   'Review'
   >>> query = ObservationQuery(limit=2)
   >>> (query.layer_id, query.limit)
   ('mech', 2)

.. autoclass:: mechscape.sdk.Project
   :members:

.. autoclass:: mechscape.sdk.Pipeline
   :members:

.. autoclass:: mechscape.sdk.RunHandle
   :members:

.. automodule:: mechscape.errors
   :members:

.. automodule:: mechscape.models.execution
   :members:
