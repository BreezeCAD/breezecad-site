"""Read section 5 of the actual generated WASM, require one bounded linear memory."""
import sys
from sections import sections
mem=iter(dict(sections(sys.argv[1]))[5])
def u32():
    value=0
    for shift in range(0,35,7):
        b=next(mem)
        value|=(b&127)<<shift
        if b<128:return value
    raise ValueError('LEB128')
if u32()!=1 or u32()!=1:sys.exit('HOLD expected 1 bounded unshared WASM32 memory')
minimum,maximum=u32(),u32()
print('linear memory pages',minimum,maximum,'max MiB',maximum/16)
if list(mem) or not 0<minimum<=maximum<=4096:sys.exit('HOLD expected <=4096 pages')
print('PASS linear bound')
