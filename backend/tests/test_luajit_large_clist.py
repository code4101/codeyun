"""Bounded binary table parsing; no Runtime or GUI simulation."""
import struct

import pytest

from backend.core.fanxiu.instrumentation.runtime_memory import (
    FanxiuRuntimeMemoryError, LuaJitReader, LuaRef, MemoryRegion,
)


NIL = LuaJitReader.tagged_pointer(0xFFFFFFFF, 0)


class TableBytes:
    def __init__(self, size=4097, *, missing=None, hash_mask=0, mapped=True):
        header = bytearray(64)
        struct.pack_into('<Q', header, 16, 0x20000)
        struct.pack_into('<Q', header, 40, 0x80000)
        struct.pack_into('<II', header, 48, size, hash_mask)
        values = [struct.pack('<Q', NIL) if i == missing else struct.pack('<d', i)
                  for i in range(min(size, 32769))]
        self.blocks = {0x1000: bytes(header),
                       0x80000: struct.pack('<QQQ', NIL, NIL, 0)}
        if mapped:
            self.blocks[0x20000] = b''.join(values)

    def read(self, address, size):
        for start, block in self.blocks.items():
            if start <= address and address + size <= start + len(block):
                return block[address-start:address-start+size]
        raise AssertionError('Out-of-bounds binary read')

    def readable_region(self, address, size):
        return next((MemoryRegion(start, start + len(block), 'r')
                     for start, block in self.blocks.items()
                     if start <= address and address + size <= start + len(block)), None)


def clist_reader(memory, count):
    reader = LuaJitReader(memory)
    # Isolate the CList wrapper contract; storage remains real encoded bytes.
    reader.fields = lambda _value: {'_dt_': LuaRef('table', 0x1000), 'count': count}
    return reader


def test_capacity_4097_preserves_lua_zero_and_last_logical_key():
    result = LuaJitReader(TableBytes()).table(0x1000)
    assert len(result['array']) == 4097
    assert result['array'][0] == 0
    assert result['array'][4096] == 4096


def test_complete_clist_has_exact_declared_keys_without_key_zero():
    rows, count = clist_reader(TableBytes(), 4096).indexed_list_items(None)
    assert count == 4096
    assert rows == [(i, i) for i in range(1, 4097)]


def test_large_clist_still_rejects_a_hole():
    with pytest.raises(FanxiuRuntimeMemoryError, match='缺少数字键 203'):
        clist_reader(TableBytes(missing=203), 4096).list_items(None)


def test_declared_count_cannot_be_satisfied_by_capacity_or_key_zero():
    with pytest.raises(FanxiuRuntimeMemoryError, match='缺少数字键 4097'):
        clist_reader(TableBytes(), 4097).list_items(None)


def test_bounded_maximum_capacity_is_supported():
    assert len(LuaJitReader(TableBytes(32769)).table(0x1000)['array']) == 32769


@pytest.mark.parametrize('memory', [TableBytes(32770), TableBytes(hash_mask=32768)])
def test_corrupt_dimensions_remain_rejected(memory):
    with pytest.raises(FanxiuRuntimeMemoryError, match='结构越界'):
        LuaJitReader(memory).table(0x1000)


def test_large_array_still_requires_a_readable_memory_span():
    with pytest.raises(FanxiuRuntimeMemoryError, match='array 地址无效'):
        LuaJitReader(TableBytes(mapped=False)).table(0x1000)
