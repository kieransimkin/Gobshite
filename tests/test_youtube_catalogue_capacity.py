"""Pure capacity policy tests; no publisher connection or corpus data."""
from gobshite.youtube_catalogue_capacity import select


def choose(rows, approved, cap):
    return select(rows,approved,cap,lambda title:None if title=='?' else title)


def test_existing_rows_preserved_below_cap():
    rows=[('a','1','A','north'),('b','2','B','south')]
    assert choose(rows,{},2)=={('a','1'),('b','2')}


def test_channel_round_robin_and_geographic_buckets():
    rows=[('a','1','A','north'),('a','2','A','north'),
          ('a','3','A','south'),('a','4','A','?'),
          ('b','5','B','north')]
    assert choose(rows,{'a':'A','b':'B'},3)=={
        ('a','1'),('a','3'),('b','5')}


def test_duplicate_watches_do_not_gain_channel_share():
    rows=[('a','1','A','north'),('alias','1','A','north'),
          ('alias','2','A','north'),('b','3','B','south')]
    assert choose(rows,{'a':'A','alias':'A','b':'B'},3)=={
        ('a','1'),('alias','2'),('b','3')}


def test_inactive_or_changed_channel_only_uses_spare_capacity():
    rows=[('old','1','A','north'),('a','2','A','north'),
          ('a','3','B','south'),('b','4','C','?')]
    assert choose(rows,{'a':'B','b':'C'},2)=={('a','3'),('b','4')}
    assert choose(rows,{'a':'B','b':'C'},3)=={('a','3'),('b','4'),('old','1')}


def test_zero_capacity_and_repeatability():
    rows=[('a',str(i),'A','north' if i%2 else '?') for i in range(20)]
    assert choose(rows,{'a':'A'},0)==set()
    assert choose(rows,{'a':'A'},5)==choose(rows,{'a':'A'},5)
    assert len(choose(rows,{'a':'A'},5))==5


def test_deficit_weighting_keeps_base_share_and_prefers_shortfall():
    rows=[('a',f'n{i}','A','north') for i in range(8)]+[
        ('a',f's{i}','A','south') for i in range(8)]
    picked=select(rows,{'a':'A'},5,lambda title:title,
                  shortfalls={'north':0,'south':1})
    assert picked=={('a','n0'),('a','s0'),('a','s1'),('a','s2'),('a','s3')}


def test_unknown_and_invalid_values_get_no_extra_weight():
    rows=[('a',f'n{i}','A','north') for i in range(4)]+[
        ('a',f's{i}','A','south') for i in range(4)]
    for gaps in ({},{'north':float('nan'),'south':2},{'north':True}):
        assert select(rows,{'a':'A'},4,lambda title:title,shortfalls=gaps)=={
            ('a','n0'),('a','n1'),('a','s0'),('a','s1')}


def test_channel_share_stays_equal_under_different_deficits():
    rows=[('a',f'n{i}','A','north') for i in range(8)]+[
        ('b',f's{i}','B','south') for i in range(8)]
    picked=select(rows,{'a':'A','b':'B'},6,lambda title:title,
                  shortfalls={'north':0,'south':1})
    assert sum(w=='a' for w,_ in picked)==sum(w=='b' for w,_ in picked)==3
