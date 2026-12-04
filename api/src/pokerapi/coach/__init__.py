"""The hand coach: explains a finished hand, with tools for every number it states.

Modules: ``context`` (what the model may see), ``tools`` (the four engine tools), ``grounding``
(number checks), ``citations`` (the ``[S<n>]`` markers), ``verify`` (checks each marker against its
passage), ``llm`` (the provider-neutral chat client) and ``agent`` (the tool loop).
"""
