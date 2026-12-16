-- Run every named test exported by a standalone project's suite.
package.path = "./vendor/?.lua;./src/?.lua;./src/?/init.lua"
package.cpath = ""
local lu = require("luaunit")
local suite = assert(dofile("tests/suite.lua"), "expected tests/suite.lua to return a table")
assert(type(suite) == "table" and getmetatable(suite) == nil, "expected a plain test table")
local tests = {}
for name, fn in pairs(suite) do
    assert(type(name) == "string" and name:match("^test[%w_]+$") and type(fn) == "function",
        "expected each suite entry to be a named test function")
    tests[#tests + 1] = {name, fn}
end
assert(#tests > 0, "no LuaUnit tests")
table.sort(tests, function(a, b) return a[1] < b[1] end)
local runner = lu.LuaUnit.new()
runner:setOutputType("tap")
local failures = runner:runSuiteByInstancesNoCmdLineParsing(tests)
local result = runner.result
assert(failures == 0 and result.selectedCount == #tests and result.successCount == #tests
    and result.skippedCount == 0, "some LuaUnit tests did not pass")
print("LUAUNIT-EXECUTED " .. #tests)
