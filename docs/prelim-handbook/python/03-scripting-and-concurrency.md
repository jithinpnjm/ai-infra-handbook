---
id: "ph-py-03"
title: "Errors, files, subprocess and concurrency"
sidebar_label: "3. Scripting and concurrency"
sidebar_position: 3
description: "Exceptions, logging, files, subprocess, robust scripts, threads, processes and asyncio."
---

# Errors, files, subprocess and concurrency

## 3.5 Errors, files, text and bytes, subprocess and system scripting

### 1. Exceptions

#### Why exceptions exist

A script has run every night for a year. One morning an engineer finds that the cleanup step deleted the wrong directory, and the job has been reporting success for months. The culprit is a bare `except:` that swallowed the typo in a variable name. Nothing failed loudly, so nobody looked.

That bug is about design. Before we get to the design, it helps to see the machinery it depends on. To see why exceptions exist at all, picture a pizza-making robot. It runs a plan written as a Python program. The plan takes an order, prepares the dough, adds the toppings and bakes the pie. Now suppose something goes badly wrong in the bake step. The oven might be broken, or the robot might miscalculate its reach and spontaneously combust. There is no point in finishing the plan, so the robot should jump straight to code that deals with the problem.

Exceptions let a program do exactly that. When something goes wrong, Python jumps to an exception handler in one step. Any work started since the handler was entered is abandoned. The handler then decides how to respond, for example by calling the fire department.

Think of an exception as a structured goto, where goto is the old jump statement that sends control to a labelled line. A `try` statement leaves a marker and runs some code. Later, an exception sends Python back to that marker, and any functions called after it are dropped. The program then resumes at the marker.

The big payoff is simpler code. You do not check a status code after every operation and every function call. You catch errors only in the places where you can actually recover from them.

#### Exception roles

Exceptions do more than report errors. They play five common roles in ordinary Python code, and each one is worth recognising.

**Error handling.** Python raises an exception whenever it finds an error while the program runs. You can catch it and recover. You can also ignore it, and then Python stops the program and prints an error message. A `try` statement is what lets your program keep going after the error.

**Event notification.** An exception can also signal a normal but important condition. Picture a search routine that raises an exception when nothing is found. That beats returning an integer result code, because a code might also be a real answer.

**Special-case handling.** Some conditions are so rare that handling them everywhere clutters the code. You can handle them once, in a handler higher up the program. An `assert` can also check that conditions hold while you develop.

**Termination actions.** The `finally` clause guarantees that closing work runs, whether or not an error happened. The `with` statement gives you the same guarantee for objects that support it.

**Unusual control flows.** Python has no go to statement and no built-in backtracking. Exceptions can still fill some of these roles. A `raise` can jump out of several nested loops, which a `break` cannot do.

#### Mechanics

An **exception** is an object that represents an error or an unusual condition. When you raise one, Python unwinds the call stack, which is the chain of functions currently waiting on each other. It keeps unwinding until it finds a matching handler. If no handler exists, the program prints a traceback and exits with status 1.

```python
try:
    value = int(text)
    result = 100 / value
except ValueError as exc:                 # specific exception first
    print(f"not a number: {exc}")
except ZeroDivisionError:
    result = float("inf")
except (KeyError, IndexError) as exc:     # multiple types
    raise                                  # bare raise re-raises the current exception with its traceback
else:                                      # runs only if no exception occurred in try
    print("ok", result)
finally:                                   # ALWAYS runs: cleanup
    print("done")
```

Python checks the handlers in order, using `isinstance`, so put specific handlers before general ones. The built-in exceptions form a family tree. At the root sits `BaseException`, and directly under it sits `Exception`, which is where almost everything you will ever catch lives. Under `Exception` sit `OSError`, which has `FileNotFoundError`, `PermissionError`, `TimeoutError` and `ConnectionError` beneath it, along with `ValueError`, `TypeError`, `RuntimeError`, `AttributeError`, `ImportError` and `StopIteration`, plus others. `KeyError` and `IndexError` both fall under `LookupError`. `KeyboardInterrupt` and `SystemExit` derive from `BaseException`, not from `Exception`, on purpose. That is why `except Exception` does not swallow Ctrl-C or `sys.exit()`.

**Never use a bare `except:`.** It also catches `KeyboardInterrupt` and `SystemExit`. Avoid `except Exception: pass` as well, because silent failure is how data loss hides. Catch the narrowest exceptions you can actually handle, and let the others propagate to a boundary that logs them and exits.

The `else` clause keeps the `try` body small. Only the code that may raise what you catch belongs there. That stops you from accidentally catching unrelated errors on the success path. The `finally` clause and the `with` statement both guarantee cleanup. Avoid a `return` inside `finally`, because it swallows exceptions.

To raise an exception, write `raise ValueError("bad value")`, and add context when you can, as in `raise ConfigError(f"missing key {key!r} in {path}")`. Chaining links one error to another. `raise NewError("...") from exc` sets `__cause__`, which makes the translation of a low-level error into a domain error explicit. Without `from`, Python still chains the errors implicitly, and it shows "During handling of the above exception, another exception occurred". Use `raise ... from None` when the original error is only noise.

An exception object gives you several handles. These include `exc.args`, `str(exc)`, `repr(exc)` and `exc.__traceback__`. Python 3.11 added `exc.add_note("hint")`, which attaches a note to the exception. `traceback.format_exc()` returns the traceback as text. `logging.exception()` logs your message together with the traceback, and you call it inside a handler.

**The `except Exc as var:` scope rule.** The name var lives only inside its `except` block. Python **automatically unbinds it (`del var`) when that block exits**, even if var held a value before the `try`. The reason is the traceback. An exception's `__traceback__` attribute points at the stack frames, and those frames hold their local variables. If var stayed bound, the exception would point back at itself through the frame, and that loop is a reference cycle. A cycle delays garbage collection and keeps memory in use. If you need the exception object after the `try` statement finishes, assign it to a separate variable inside the handler:

```python
# In the book's examples:
X = 99
try:
    1 / 0
except Exception as X:
    print(X)               # division by zero
    saveit = X             # assign to another name if you need the exception after the block
# Here X is unbound (raises NameError: name 'X' is not defined), whereas saveit is ZeroDivisionError('division by zero')
```

**Custom exceptions.** Name each exception after the condition it reports, such as `NodeUnreachable`. Derive it from `Exception`. Never use a standalone class that does not inherit from `BaseException`. Group related library exceptions under a common superclass. In *Learning Python*, chapter 35, `class NumErr(Exception): pass` serves as that category. Its subclasses `Divzero(NumErr)`, `Oflow(NumErr)` and `Uflow(NumErr)` inherit from it. A caller who writes `except mathlib.NumErr:` also catches future subclasses such as `Uflow`, without editing the `except` list. The same book's other example uses `General` as the category, with `Specific1` and `Specific2` in `categoric.py`.

Any positional arguments you pass to `Exception(...)` are stored in the `exc.args` tuple and shown by `str(exc)`. To customize that display, override `__str__` rather than `__repr__`, because the built-in `BaseException` already defines `__str__`. The better approach is to attach explicit attributes and methods. In `parsely.py`, the example `class FormatError(Exception): def __init__(self, line, file): self.line = line; self.file = file; def logerror(self): ...` stores the line and the file on the exception and adds a method for logging.

**Control flow and nested `try` statements.** *Learning Python* covers this in chapters 33, 34 and 36, and its `action1..3` functions show the nesting. Python does not undo mutations made before an exception. `L.append('added')` inside a `try` block stays in `L` after `except IndexError:` runs. Also, once an `except` block finishes, execution continues after the `try` statement. It does not return to the line that raised the error.

Python keeps a stack of active `try` handlers at runtime. That holds whether the `try` statements nest across function calls, as in `action1 -> action2 -> action3` in `nested_exc_normal.py`, or nest in the source text. When an exception is raised, Python unwinds to the nearest matching `except`. Along the way it runs **every** enclosing `finally` block, as in `Inner try` -> `Outer try`.

Inside an `except` handler without an `as var` target, **`sys.exception()`**, added in Python 3.11, returns the active exception instance directly. **`sys.exc_info()`** returns the three-item tuple `(exc_type, exc_value, exc_traceback)`. The `traceback.print_exc(file=open('badly.txt', 'w'))` call in `badly.py` and the `traceback.format_exc()` call both work from that information.

Two classic bugs show why a bare `except:` is dangerous. The first is in `exiter.py`, from *Learning Python*, chapter 36. `sys.exit(62)` raises `SystemExit`, which is a subclass of `BaseException` and not of `Exception`. A bare `except:` catches it and ignores the exit request, so the program prints `Got it` and then `Continuing...` instead of terminating. The second bug involves a typo. In `try: x = myditctionary[key] except: x = None`, the misspelled name raises `NameError`. The bare `except:` swallows that error and turns the typo into silent data corruption. The traceback that would have pointed at the line is gone.

```python
class OpsError(Exception):
    """Base class for errors in this tool."""
class ConfigError(OpsError): ...
class RemoteError(OpsError):
    def __init__(self, host, status, body=""):
        super().__init__(f"{host}: HTTP {status}")
        self.host, self.status, self.body = host, status, body

def load_config(path):
    try:
        text = Path(path).read_text(encoding="utf-8")
    except FileNotFoundError as exc:
        raise ConfigError(f"config file not found: {path}") from exc
    ...
```

**Assertions.** An `assert` statement checks a programmer's assumption, such as an internal invariant or a test condition. *Learning Python*, chapter 34, shows it in `asserter.py`. The statement `assert cond, "message"` works like `if __debug__: if not cond: raise AssertionError("message")`. Run Python with `python -O`, and `__debug__` becomes `False`, so every assert is compiled out completely. For that reason, never use assertions for input validation or security checks, because the check disappears in exactly the builds that matter.

**Warnings.** Call `warnings.warn("x is deprecated", DeprecationWarning, stacklevel=2)` to report a deprecation. The `stacklevel` argument decides which caller the warning is blamed on, so `2` points at the code that made the call. You control warnings with `-W` flags and filters. Tests can turn them into errors.

**Exception groups (3.11, *Learning Python*, chapter 35).** A script that waits on a whole rack of hosts can fail in several ways at once, and one exception object cannot carry them all. Python 3.11 added `ExceptionGroup` for exactly that. An example is `ExceptionGroup("batch failed", [IndexError(), TypeError(1), TypeError(2)])`. The **`except*`** clause handles part of a group. In the example, `except* IndexError as E:` followed by `except* TypeError as E:` lets one `try` statement run **multiple** handler clauses. Each `E` is bound to a sub-`ExceptionGroup` that holds the matching exceptions, available as `E.exceptions`. Any unmatched exceptions continue upward in a new `ExceptionGroup`. The `asyncio.TaskGroup` class, covered in chapter 3.6, uses this mechanism. Keep two limits in mind. You cannot mix `except*` with a plain `except` in the same `try`, and you cannot put `return`, `break` or `continue` inside an `except*` clause.

**Context managers.** A `with` statement guarantees deterministic teardown for objects such as `decimal.localcontext()`, `threading.Lock()` and files. You can list several managers in one statement, as in `with expr1 as v1, expr2 as v2:`. In Python 3.10 and later, you can also write the list across several lines in parentheses, as in `with (open('lines1.txt') as input, open('uppers.txt', 'w') as output):`.

*Fluent Python*, chapter 18, builds a `LookingGlass` class across Examples 18-1 to 18-8. The handbook models those examples in `code/part03/python_errors_files_subprocess.py`. Its `__enter__(self)` method patches `sys.stdout.write` so that printed strings come out reversed, and it returns `'JABBERWOCKY'` to the `as what` variable. Its `__exit__(self, exc_type, exc_value, traceback)` method restores `sys.stdout.write`. If `exc_type is ZeroDivisionError`, it logs a divide-by-zero message and returns `True`, which suppresses the exception. Returning `True` is the switch: any other value lets the exception continue.

When you write the same idea as a `@contextlib.contextmanager` generator, such as `@contextmanager def looking_glass():`, you must wrap the `yield` in a `try ... finally:` block. The shape is `try: yield 'JABBERWOCKY' except ZeroDivisionError: ... finally: sys.stdout.write = original_write`. The reason is that an unhandled exception inside the `with` body is thrown into the generator at the `yield` point, through `gen.throw(exc)`. That is why the restore step belongs in the `finally` block, where nothing can skip it.

When a function must enter a dynamic number of context managers, such as one file for each name in a list, avoid nesting `with` blocks by hand. Use **`contextlib.ExitStack`** instead, as in `with ExitStack() as stack: files = [stack.enter_context(open(f)) for f in filenames]`. On exit, it unwinds all the registered callbacks and context managers in LIFO order.

#### Catching exceptions

Some programs must stay running after an internal error. A server that quits on the first bad index is not much use to anyone. For those, you wrap the risky call in a `try` statement and catch the exception yourself.

```python
try:
    fetcher(food, 5)
except IndexError:          # handle the error here
    print('got exception')
```

When an exception is raised while the `try` block runs, Python jumps to the block under `except`. The handler wraps a nested block of code. If you type a top-level `try` into a REPL, leave out the `...` continuation prompts. The `except` and `finally` lines must line up with their `try`, and indentation is what does the lining up.

Inside a real function, the handler lets the program carry on:

```python
def catcher():
    try:
        fetcher(food, 5)
    except IndexError:
        print('got exception')
    print('continuing')

catcher()
```

This prints `got exception` and then `continuing`. The program resumes after the whole `try` statement, so the default message never appears. Python cannot return to the line that failed. You would have to run that code again. Functions that the error exited lose their variables, and they cannot be resumed. In other words, the `try` serves as both the catch point and the resume point.

Python also leaves earlier work in place. Changes to mutable objects and to global names survive the error, which is worth knowing before you design a retry.

```python
L, S = [], 'text'

def modder():
    L.append('added')           # change a mutable object
    global S; S = 'changed'     # change a global name
    fetcher(food, 5)            # raise an exception

try:
    modder()
except IndexError:
    print('got exception')

L, S    # (['added'], 'changed')
```

Once you know that, the behaviour is easy to live with. A `try` can also use `except*` clauses to handle several exceptions at once. That feature is convoluted and has a narrow scope, so study it after you master the basics.

#### Raising exceptions

Your own code can detect a bad state too. When it does, signal the problem the same way Python does, with the `raise` statement. Raising is how your code reports trouble to the rest of the program.

```python
try:
    raise IndexError            # trigger the exception ourselves
except IndexError:
    print('got exception')
```

This prints `got exception`. Exceptions you raise yourself get caught just like the ones Python raises. If nothing catches them, they reach the default handler and stop the program, which looks like this:

```
Traceback (most recent call last):
File "<stdin>", line 1, in <module>
IndexError
```

The `assert` statement is a conditional `raise`. It fires only when its test is false, and it is mostly used for debugging and sanity checks during development. Here the test `1 < 0` is false, so Python raises `AssertionError` with the message `Not in this universe!`.

```python
assert 1 < 0, 'Not in this universe!'
```

A `raise` can also use a `from` clause to chain exceptions. You will not use this often, but it adds useful context in the right place.

#### User-defined exceptions

Built-in names such as `IndexError` cannot describe every problem. A failed pizza, for example, needs its own name. You create one by writing a class that inherits from a built-in exception, usually `Exception`. Inheritance is how the new name joins the family tree, so existing handlers still recognise it.

```python
class Combust(Exception): pass      # user-defined exception

def makePizza():
    raise Combust()                 # raise an instance

try:
    makePizza()
except Combust:                     # catch the class name
    print('got exception')
```

This prints `got exception`. Exception classes let a script build categories. Each class can inherit behaviour, hold state and define methods. An `as` clause on `except` hands you the exception object itself.

An exception class can also control the message it shows when nothing catches it:

```python
class Combust(Exception):
    def __str__(self):
        return 'Call the fire department!...'

raise Combust()
```

Because nothing catches this one, the default handler prints the usual traceback. The last line shows the class name, followed by the text your `__str__` method returned.

#### Termination actions with `finally`

Some steps must run no matter how a block ends. Closing a file is the usual example, because a half-open file holds data in a buffer that nobody will flush. The `finally` clause guarantees that these closing steps run, whether or not your program raised an exception. Putting cleanup code after a call is a weak fix, because that code never runs when the call raises an error.

```python
fetcher(food, 4)
print('after fetch')
```

If fetcher raises an exception, the `print` is skipped. A `try` with a `finally` clause fixes that. Its `finally` block runs on the way out, whether or not an error happened.

```python
try:
    fetcher(food, 4)
finally:
    print('after fetch')
```

When nothing goes wrong, the `finally` block runs and the program continues after the `try`. Now look at the error case inside a function:

```python
def after():
    try:
        fetcher(food, 5)
    finally:
        print('after fetch')
    print('after try?')
```

Calling `after()` prints `after fetch` first, and then the traceback follows. You never see `after try?`, because control does not come back after the `try` when an exception occurs. Python runs the `finally` block and then passes the exception up. Here, the handler above is the default one, which is why the program ends.

If the index is legal, both lines run:

```python
def after():
    try:
        fetcher(food, 4)
    finally:
        print('after fetch')
    print('after try?')
```

This prints `after fetch` and then `after try?`. Use `except` when you can recover from an error, such as one raised by a third-party library. Use `try` with `finally` to make sure files close and server connections end. You can combine `except` and `finally` in one `try`, and the `finally` block still runs either way.

For some object types, the `with` statement offers a shorter form. It runs the object's setup and cleanup methods, so the cleanup happens even if the block raises an exception.

```python
with open('pizzarobot.txt', 'w') as file:     # always close the file on exit
    file.write('Catch fire!\n')
```

This form needs fewer lines, but it works only with object types that support it. `try`/`finally` is the more general tool. When `with` is not supported, `try`/`finally` is often simpler than writing a class. The `with` statement can also run startup actions, and it accepts your own context managers.

#### Exceptions and backtracking

Backtracking means undoing the work already done before a jump back to an earlier point. Python exceptions do not work that way. Local variables in the functions called inside a `try` are discarded. Changes to globals and to objects stay in place.

You can still build backtracking yourself. Pair exceptions with logic that unwinds your assignments. Generators, covered in *Learning Python*, chapter 20, do not backtrack fully either. They save their state and resume when `next()` asks for the next value. For more on true backtracking, look at books on AI or at the Prolog and Icon languages.

#### Why exceptions save code

In languages without exceptions, you check every result by hand. Here is a C-style sketch of a function that runs several steps.

```c
int run_job(void) {
    if (doFirstThing() == ERROR)
        return ERROR;
    if (doNextThing() == ERROR)
        return ERROR;
    ...
    return doLastThing();
}
```

Robust C code often has as much error checking as real work. Python does not need that much care. You wrap a large part of the program in a handler, and you write only the steps that do the work.

```python
def do_stuff():
    do_first_thing()    # no error checks here,
    do_next_thing()     # so we do not need to detect errors
    ...
    do_last_thing()

if __name__ == '__main__':
    try:
        do_stuff()      # the one place where we check results
    except Exception:
        bad_ending()
    else:
        good_ending()
```

The *Learning Python* version uses a bare `except:`. This handbook prefers `except Exception:`, since a bare `except:` also catches Ctrl-C and `sys.exit()`. Control jumps straight to the handler when an error happens. You do not guard every line, and the normal path runs no extra checks. Python also finds many errors on its own, so your code often never has to look for them.

#### Exception idioms

Exceptions do more than report errors. Several common patterns use them as a control-flow tool. Each pattern is a small, structured way to jump somewhere else in the program, and each one is worth adding to your vocabulary.

#### Breaking out of several loops

Python's `break` exits only the closest loop. When you need to leave three nested loops at once, a `raise` can do it. In this role, `raise` works like a go to, and the `except` clause with its exception name takes the place of a label. You can jump only out of code wrapped in a `try`. That limit is useful, because a truly arbitrary go to makes code hard to follow.

The next example shows the pattern. The `raise` inside the `for` loop leaves all three loops in one step.

```python
class Exitloop(Exception): pass

try:
    while True:
        while True:
            for i in range(10):
                if i > 3: raise Exitloop    # break exits just one level
                print('loop3: %s' % i)      # raise can exit many
            print('loop2')
        print('loop1')
except Exitloop:
    print('continuing')                     # Or just pass, to move on
print(f'{i=}')                              # Loop variable not undone
```

```
$ python3 breaker.py
loop3: 0
loop3: 1
loop3: 2
loop3: 3
continuing
i=4
```

If you change the `raise` to a `break`, you get an infinite loop. The `break` leaves only the innermost `for` loop, and the program then lands back in the second-level `while` loop. Try that change yourself, but keep Ctrl+C ready to stop it.

The variable `i` keeps its value after the `try` ends. Assignments made inside a `try` are not undone in general. Local variables in functions that a `raise` exits are discarded, because they leave the call stack.

#### Exceptions that are signals, not errors

A log reader loops over lines from a pipe, and then the pipe closes. That is not a failure. It is the signal to stop, and Python delivers it as an exception like any other.

In Python, every error is an exception, but not every exception is an error. A file's read methods return an empty string at the end of a file. The built-in input function reads one line from `sys.stdin` on each call. At end-of-file, it raises `EOFError` instead.

An empty string from input means a blank line, not the end of the input. Here, `EOFError` is only a signal. Unless end-of-file should stop the whole script, wrap input in a `try` inside a loop.

```python
while True:
    try:
        line = input()             # Read line from stdin
    except EOFError:
        break                      # Exit loop at end-of-file
    else:
        ...process next line here...
```

Other built-in exceptions also act as signals. Calling `sys.exit()` raises `SystemExit`. Pressing Ctrl+C raises `KeyboardInterrupt`. Some built-in exceptions represent warnings instead of errors, and some of these flag deprecated language features. The standard library manual describes the built-in exceptions, and the `warnings` module documents the ones raised as warnings.

#### Raising to signal a result

User-defined exceptions can signal normal conditions, not only errors. Picture a search routine that raises an exception when it finds a match. The caller reads the `try`/`except`/`else` statement like an `if`/`else` test on the return value, and no status flag is needed.

```python
class Found(Exception): pass

def searcher():
    if …success…:
        raise Found()              # Raise exceptions instead of returning flags
    else:
        return

try:
    searcher()
except Found:                      # Exception if item was found
    …success…
else:                              # else returned: not found
    …failure…
```

This pattern also helps when a function cannot return a special value to mean failure. A sentinel is a special return value, such as None, that stands for "no result." If every object can be a valid return value, no sentinel is safe. An exception can carry the failure without touching the return value at all.

```python
class Failure(Exception): pass

def searcher():
    if …success…:
        return founditem
    else:
        raise Failure()

try:
    item = searcher()
except Failure:
    …not found…
else:
    …use item here…
```

Because Python is dynamically typed and polymorphic to the core, exceptions are generally preferred over sentinel return values for these cases.

#### Closing files and server connections

Exception tools also make sure resources are released, whether or not an error happens. Some servers need a connection closed before a session ends. Output files may need a `close` to flush their buffers to disk. Input files hold file descriptors until they are closed. CPython closes open files when it garbage-collects them, but that timing is not always predictable or reliable. A process that leaks file descriptors eventually runs out of them.

The most general way to guarantee cleanup for one block of code is `try`/`finally`.

```python
myfile = open('somefile', 'w')
try:
    ...process myfile...
finally:
    myfile.close()
```

Some objects are easier to handle with a context manager. A `with` statement closes or cleans up the resource for you.

```python
with open('somefile', 'w') as myfile:
    ...process myfile...
```

Compare the two forms with the termination-action section above, and decide for yourself which one reads better.

#### Outer try for debugging

You can also replace Python's default top-level error handling with your own. Wrap the whole program, or one call into it, in an outer `try`. An empty `except` then catches any uncaught exception, and the program does not end with the default error message.

To learn what happened, read the result of `sys.exc_info()`. It returns a tuple, and its first two items are the exception's class and the instance that was raised.

```python
try:
    ...run program...
except:                            # All uncaught exceptions come here
    import sys
    print('uncaught!', sys.exc_info()[0], sys.exc_info()[1])
```

Developers use this structure to keep a program running after an error, and it is useful for testing too. If you put it inside a loop, you can run more tests without restarting the program.

#### Running in-process tests

A test driver can combine these patterns. It imports other code and runs the tests inside the same process. The sketch below sends the results to a log file.

```python
import sys
log = open('testlog', 'a')
from testapi import moreTests, runNextTest, testName

def testdriver():
    while moreTests():
        try:
            runNextTest()
        except:
            print('FAILED', testName(), sys.exc_info()[:2], file=log)
        else:
            print('PASSED', testName(), file=log)

testdriver()
```

The `try` keeps the driver going after one test fails. Without it, an uncaught exception in any test would end the driver. The empty `except` catches any error from a test case and records it with `sys.exc_info`. The `else` runs only when the test succeeds.

This boilerplate fits code that tests imported functions, modules and classes. Testing external programs needs a different approach. You check status codes or output from tools such as `os.system` and `os.popen`. Those tools do not usually raise exceptions for errors in external programs, and the test cases may run in parallel with the driver.

The testing tools in the development section below, `doctest` and PyUnit, go further. Both compare expected output with actual results.

#### Exception design tips and gotchas

Most exception mistakes come from design choices, not from syntax. Exceptions are easy to use in Python. The hard part is choosing how specific each `except` should be, and how much code to put inside each `try`.

**What to wrap.** You could wrap every statement in its own `try`, but that would be silly, because those `try` statements would then need wrapping too. The book suggests a few rules of thumb. Wrap operations that often fail, such as file opens and socket calls that touch system state. Some failures should stop the program instead. In a simple script, a failure that blocks the rest of the work may be better left to kill the program. Python usually prints a useful message rather than crashing hard, which is often the best outcome.

Cleanup that must run either way belongs in `try`/`finally`, unless a context manager is available through `with`. Wrapping one function call in a single `try` often means less code than wrapping each step inside the function, because every exception raised in that function travels up to the one `try`.

The kind of program also matters. Servers, test runners and GUIs generally must catch and recover from exceptions. A simple one-shot script often skips exception handling, because any failure means it must stop anyway.

**Catching too much.** An empty `except` clause catches every exception. That is easy to write, and sometimes it is what you want. It can also catch an error that another `try` elsewhere was waiting for:

```python
def func():
    try:
        ...                        # IndexError is raised in here
    except:
        ...                        # But everything comes here and dies!

try:
    func()
except IndexError:                 # Exception should be processed here
    ...
```

A broad handler can also catch critical events you never meant to touch. Memory errors, program typos, iteration stops, keyboard interrupts and system exits all raise exceptions in Python. Unless you are writing a debugger or a similar tool, your code should usually let these pass.

A call to `sys.exit(statuscode)` ends a script early. It raises the built-in `SystemExit` exception, so `try`/`finally` handlers run on the way out. An empty `except` can block that exit without you noticing. The next example shows the problem.

```python
import sys

def bye():
    sys.exit(62)                   # Crucial error: abort now!

try:
    bye()
except:
    print('Got it')                # Oops--we ignored the exit
print('Continuing...')
```

```
$ python3 exiter.py
Got it
Continuing...
```

The script keeps going after the call to shut it down. That is the surprise: you may not expect every kind of exception an operation can raise. The built-in `Exception` superclass helps here, because `SystemExit` is not a subclass of it.

```python
try:
    bye()
except Exception:                  # Won't catch exits, but _will_ catch many others
    ...
```

`Exception` is still a broad net. It catches nearly every built-in exception except the exit events. It can take exceptions meant for other parts of the program, and it also catches programming errors, which should usually pass through. An empty `except` or `Exception` can effectively turn off Python's error reporting, which makes mistakes hard to notice.

Now watch the same mistake in a smaller shape.

```python
mydictionary = {...}
...
try:
    x = myditctionary[key]         # Oops: misspelled name
except:
    x = None                       # Assume we got KeyError – only - here
...continue here with x...
```

The coder assumes that a dictionary lookup can fail in only one way, with a missing key. The name `myditctionary` is misspelled, so Python raises a `NameError` instead. The handler catches that error and silently fills in None, which hides the bug. Catching `Exception` here would do exactly the same thing.

If that code runs far from where `x` is used, finding the bug becomes a long debugging task.

As a rule of thumb, be as specific as you can in your handlers. Empty `except` clauses and `Exception` catchers are convenient, but they are easy to get wrong. In this example, listing `KeyError` avoids catching unrelated events. In a simple script, a catch-all may be worth the risk. In general, broad handlers cause trouble.

A few related tools are worth knowing. The `atexit` standard-library module lets a program run code at shutdown. `sys.excepthook` can change what the top-level exception handler does. The `os._exit` call ends a program the way `sys.exit` does, but it stops immediately. It skips cleanup, including `atexit` handlers, and no `try` can intercept it. The book notes that it is mostly used in spawned child processes, a topic beyond its scope.

**Catching too little.** Being too specific can cause trouble too. When you list specific exceptions, you catch only those. If the code later raises a new exception, you may need to find and update every list that should catch it.

```python
try:
    ...
except (MyExcept1, MyExcept2):     # Breaks if you add a MyExcept3 later
    ...
```

Class-based categories avoid that maintenance trap. If you catch a common superclass, new subclasses need no change to the `except` clause.

```python
try:
    ...
except CommonCategoryName:         # OK if you add a MyExcept3 subclass later
    ...
```

Design goes a long way here. Be neither too general nor too specific in your handlers, and choose the size of each `try` wisely. In a large system, your exception policy belongs to the overall design, not to whichever function was being edited last.

#### Summary of exception tools

Exceptions are a control-flow tool. Python raises them, or your own code does. If nothing catches one, the default handler prints the error and stops the program. A `try` statement catches and recovers, and its `finally` block runs cleanup either way. `raise` and `assert` trigger exceptions on demand, and `with` handles termination work for objects that support it.

This part of *Learning Python* ended with a survey of design concepts, common exception use cases and a short tour of development tools. Along with the rest of the core material, it covers the subset of Python that most programmers use. Keep the design rules in mind. Be specific in handlers, let unexpected errors reach one top-level handler, and remember that a bare `except:` also catches `SystemExit`.

#### Error-handling strategy for tools and services

1. **Fail fast on programmer errors and invalid input.** Validate config and arguments at the boundary, right away, with clear messages.
2. **Handle expected operational failures where you can do something sensible.** Network timeouts, missing files, 404s and lock contention are the usual examples. You can retry with backoff, skip with a log, fall back, or translate the failure into a domain error.
3. **Do not catch what you cannot handle.** Let unexpected exceptions bubble up to one top-level handler, which logs the traceback and exits non-zero.
4. **Preserve information.** Chain exceptions, include identifiers such as the host, path or request id in messages, and log tracebacks once rather than at every level.
5. **Make cleanup unconditional and idempotent.** Use `with` or `finally` for it.
6. **Be explicit about partial failure.** When you process 500 hosts, collect results per host, report a summary, and exit non-zero if any failed. Do not abort at the first error, and do not hide failures.
7. **Limit retries to transient errors and idempotent operations.** Use exponential backoff with jitter and a cap, limit both attempts and total time, and log each attempt. Libraries include `tenacity`, `backoff`, or a small helper from chapter 3.1.
8. **Set timeouts everywhere**, on network and subprocess calls, because the default is often "forever".

```python
import sys, logging
log = logging.getLogger("myops")

def main(argv=None) -> int:
    try:
        args = parse_args(argv)
        results = run(args)
    except OpsError as exc:
        log.error("%s", exc)                  # expected, user-facing errors: message only
        return 2
    except KeyboardInterrupt:
        log.warning("interrupted"); return 130
    except Exception:
        log.exception("unexpected failure")   # bug: full traceback
        return 1
    failed = [r for r in results if not r.ok]
    for r in failed: log.error("%s failed: %s", r.host, r.error)
    return 1 if failed else 0

if __name__ == "__main__":
    raise SystemExit(main())
```

Conventional exit codes are worth knowing, because they are the only part of a failure that the caller always sees. `0` means success, and `1` means a general error. `2` signals a usage or argument error, which argparse also uses. The shell reports `126` or `127` when a command is not executable or not found. A status of `128+N` means the process was killed by signal N, so `130` is SIGINT and `143` is SIGTERM. When callers such as CI, systemd or schedulers need to tell codes apart, use documented codes. For example, EX_TEMPFAIL 75 requests a retry.

### 2. Logging

A job fails halfway through a sweep of the fleet, and someone opens the terminal where it ran. The window is full of progress lines, the useful one has scrolled away, and the output was piped into a file that the next run overwrote. The normal output of a program is rarely enough at that moment. You need to know which host failed, when it failed and what the script was trying to do.

That is the job of logging. Use `print` for program output. Use **`logging`** for diagnostics, which come with levels, destinations and structure.

```python
import logging, sys

def setup_logging(verbosity=0, json_logs=False):
    level = {0: logging.WARNING, 1: logging.INFO}.get(verbosity, logging.DEBUG)
    handler = logging.StreamHandler(sys.stderr)                  # logs to stderr; stdout stays clean for data
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)-8s %(name)s: %(message)s", "%Y-%m-%dT%H:%M:%S%z"))
    root = logging.getLogger(); root.setLevel(level); root.handlers[:] = [handler]

log = logging.getLogger(__name__)         # one logger per module; never configure handlers in library code
log.debug("polling %s", host)             # lazy formatting: args formatted only if the record is emitted
log.info("started job %s on %d nodes", job_id, len(nodes))
log.warning("retrying %s in %.1fs", host, delay)
log.error("failed to reach %s", host, exc_info=True)       # attaches the current traceback
log.exception("unexpected")               # error + traceback (use inside except)
log.critical("out of disk")
```

Pick the level with care. The levels are DEBUG, INFO, WARNING, ERROR and CRITICAL. Set them through configuration or environment variables, not by editing code.

Use `%s` placeholders instead of f-strings in log calls. The arguments are formatted only when the record is emitted, which costs less when a level is disabled. Consistent message formats also aggregate more cleanly.

Libraries should get a logger and add `logging.NullHandler()`. Applications configure their handlers once, at startup.

Logs can go to several destinations. stderr is a good default, because containers and systemd capture it into the journal. Other choices are `RotatingFileHandler`, `TimedRotatingFileHandler`, `SysLogHandler`, `SocketHandler`, and `QueueHandler`, which gives non-blocking logging. For declarative setups, use `logging.config.dictConfig`.

Structured logging writes JSON lines with fields such as `host`, `job_id` and `duration_ms`. Those logs are far easier to search, and a query can select one host across a month of runs. You can use `structlog`, `python-json-logger` or a custom `Formatter`. Include a correlation or request id, and redact secrets and personal data.

Do not log inside tight loops at INFO. Log summaries and sampled details instead, and include units.

In containers, log to stdout and stderr and let the platform ship the logs, as the chapter on observability describes.

### 3. Files and paths

A training job dies while it is writing the manifest that lists its checkpoint files. The next job starts, reads a file that ends in the middle of a line, and fails in a place that has nothing to do with the cause. Later that week, two operators run the same cleanup script at the same time and delete each other's work.

Many production failures come down to files like these. Both problems start with how you open, write and lock a file.

#### `open()` and modes

```python
with open(path, "r", encoding="utf-8", errors="strict", newline=None) as f: ...
# modes: 'r' read text, 'w' truncate+write, 'a' append, 'x' exclusive create (fails if exists), '+' read/write, 'b' binary
with open("/tmp/x.bin", "rb") as f:
    header = f.read(16); f.seek(0, 2); size = f.tell(); f.seek(0)
for line in f_text: ...        # iterate lazily
data = f.read(); f.readlines(); f.readline(); f.write("text"); f.writelines(items); f.flush(); os.fsync(f.fileno())
```

Text mode decodes and encodes with the `encoding` you pass, and it translates newlines. Always specify the encoding for text, such as `utf-8`. Binary mode returns `bytes` instead, and it does no decoding at all.

Python buffers file writes. A buffer is a staging area in memory, so a program can send many small writes to the kernel in a few large pieces. `flush()` pushes Python's buffer to the OS. `os.fsync()` forces the data onto disk, which durability requires, for example before you rename a checkpoint. `buffering=0` makes a binary file unbuffered, and line buffering comes from `buffering=1` or the `-u` flag.

Always use `with`. It closes the file even when an exception occurs. Never leave file handles to the garbage collector.

For streaming, iterate line by line with `for line in f`. A `read()` loads the whole file into memory, which suits only small files.

Large files need other tools. Chunked reads, such as `iter(lambda: f.read(1<<20), b"")`, handle one piece at a time. `mmap` gives random access without copying, as in `mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ)`. `os.sendfile` and `shutil.copyfileobj` move data without loading it all at once.

For logs and file names that may contain invalid UTF-8, use `errors="replace"`, `errors="backslashreplace"` or `errors="surrogateescape"`. Of these, `surrogateescape` round-trips arbitrary bytes.

#### `pathlib`

```python
from pathlib import Path
p = Path("/etc/kubernetes") / "manifests" / "kube-apiserver.yaml"      # '/' joins
p.exists(), p.is_file(), p.is_dir(), p.is_symlink(), p.stat().st_size, p.stat().st_mtime, p.resolve(), p.parent, p.name, p.stem, p.suffix, p.suffixes, p.with_suffix(".bak"), p.relative_to("/etc"), p.expanduser()
p.read_text(encoding="utf-8"); p.write_text("x\n", encoding="utf-8"); p.read_bytes(); p.write_bytes(b"")
p.mkdir(parents=True, exist_ok=True); p.touch(); p.unlink(missing_ok=True); p.rename(q); p.replace(q); p.rmdir()
Path("/var/log").glob("*.log"); Path("/data").rglob("*.parquet"); sorted(Path(".").iterdir())
Path.home(), Path.cwd(), Path(__file__).resolve().parent
p.chmod(0o640); p.owner(); p.group(); os.chown(p, uid, gid)
p.walk()                       # 3.12+: like os.walk
```

Prefer `pathlib` over string manipulation and `os.path`. A `Path` object knows how to join names, so you stop worrying about where the slashes go. Most standard functions accept `Path` objects directly, because they implement `os.PathLike`. `os.scandir` is the fast, low-level directory iterator behind `os.walk`, and it returns file type information without extra `stat` calls. When you work with millions of files on a parallel file system, minimise metadata operations. Avoid a `stat` per file where you can, batch the work, or use the file system's own tools.

#### Safe writes: atomic replace

Writing a file in place can leave it truncated. That happens if the process crashes or the disk fills up, and readers may see partial content in the meantime. The safer pattern writes to a temporary file in the same directory, which keeps it on the same file system. It then flushes and fsyncs the file, and finally calls `os.replace()`, which performs an atomic rename. Readers see the old file or the new one, never a half-written mixture.

```python
import os, tempfile
from pathlib import Path

def atomic_write(path, data: str | bytes, mode=0o644):
    path = Path(path); path.parent.mkdir(parents=True, exist_ok=True)
    binary = isinstance(data, bytes)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb" if binary else "w", **({} if binary else {"encoding": "utf-8"})) as f:
            f.write(data); f.flush(); os.fsync(f.fileno())
        os.chmod(tmp, mode)
        os.replace(tmp, path)                      # atomic on POSIX
        dirfd = os.open(path.parent, os.O_DIRECTORY); os.fsync(dirfd); os.close(dirfd)    # persist the rename
    except BaseException:
        Path(tmp).unlink(missing_ok=True); raise
```

Use this pattern for config files, state files, checkpoint manifests and anything other processes read. Network file systems need care. NFS and Lustre keep atomic rename within a directory on most setups, but their caching and consistency rules differ, so test before you rely on it.

#### Temporary files and directories

Python offers `tempfile.TemporaryDirectory()`, `NamedTemporaryFile(delete=False)`, `mkstemp()` and `mkdtemp()`. `mkstemp()` creates secure, unique files with mode 0600. Never build temp file names yourself in `/tmp`, because predictable names enable symlink attacks and collisions. Clean up with context managers, and place large scratch data on the right file system by setting `TMPDIR`.

#### Permissions, ownership and umask

Several calls manage permissions and ownership: `os.chmod`, `os.chown`, `os.umask`, `Path.chmod`, and `stat` modes such as `stat.S_IRUSR`. `os.access` also exists, but beware of TOCTOU races with it. Create secret files with restrictive modes from the start, using `os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)`. Do not create the file first and chmod it afterward, because the file is readable to others while it waits. Check your `0o` octal literals carefully.

#### Locking and races

Concurrent scripts can corrupt shared state. A cron job may overlap with its own previous run, or two operators may run the same tool at once. Several options guard against this. A **lock file** can use `fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)`, which is advisory and is released when the process exits. Advisory means the kernel enforces it only for programs that ask for the lock. You can also create the file exclusively with `os.open(path, O_CREAT | O_EXCL)`, use the `filelock` library, wrap the `flock` command, or use database or etcd leases for distributed locks.

Avoid TOCTOU races, where TOCTOU stands for time of check to time of use. The gap between the check and the use is where another process slips in. Instead of writing `if not exists: create`, attempt the operation and handle the exception. Examples are `open(..., "x")`, `os.mkdir` and `Path.mkdir(exist_ok=True)`.

```python
import fcntl, sys
lock = open("/run/myops.lock", "w")
try:
    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
except BlockingIOError:
    sys.exit("another instance is running")
```

#### `shutil`, archives and compression

The `shutil` module covers everyday file work. `shutil.copy2` preserves metadata, and `copytree(dirs_exist_ok=True)` copies a whole tree. You will also use `move`, `rmtree`, `disk_usage`, `which`, `make_archive` and `unpack_archive`. `rmtree` is dangerous, so validate the path before you call it. `Path.walk` requires Python 3.12 or later.

Archives come from `tarfile`, `zipfile`, `gzip`, `bz2`, `lzma` and `zlib`. Be careful with `tarfile` when you extract untrusted archives, because of path traversal, where a member name such as `../` writes outside the directory you chose. Use `filter="data"` on Python 3.12 or later, or validate each member yourself. For integrity checks, `hashlib.sha256` can stream a digest, as in `for chunk in iter(lambda: f.read(1<<20), b""): h.update(chunk)`.

Use the atomic pattern for any file that other processes read, and test it on your network file system.

### 5. Data formats

A node-pool config writes `region: no` for Norway, and the YAML loader hands the program a boolean False. A metrics export contains a `NaN` that the next tool in the chain refuses to read. Configuration and data arrive in many shapes, and each parser has its own traps. The examples below show the safe call for each format.

```python
import json, csv, tomllib, configparser
# JSON
data = json.loads(text); text = json.dumps(data, indent=2, sort_keys=True, ensure_ascii=False, default=str)
with open("x.json", encoding="utf-8") as f: data = json.load(f)
for line in open("events.jsonl", encoding="utf-8"): rec = json.loads(line)          # JSON Lines: stream-friendly
# YAML (PyYAML)
import yaml
cfg = yaml.safe_load(open("cfg.yaml", encoding="utf-8"))             # never yaml.load on untrusted input (arbitrary object construction)
yaml.safe_dump(cfg, sort_keys=False, default_flow_style=False)
docs = list(yaml.safe_load_all(open("k8s.yaml")))                    # multi-document manifests
# TOML (read-only stdlib since 3.11; use tomli-w to write)
cfg = tomllib.loads(Path("pyproject.toml").read_text(encoding="utf-8"))
# CSV
with open("nodes.csv", newline="", encoding="utf-8") as f:
    for row in csv.DictReader(f): ...
with open("out.csv", "w", newline="", encoding="utf-8") as f:
    w = csv.DictWriter(f, fieldnames=["name", "gpus"]); w.writeheader(); w.writerows(rows)
# INI
cp = configparser.ConfigParser(); cp.read("/etc/app.ini"); cp["db"].getint("port", fallback=5432)
```

Choose each format for its purpose. Use JSON for machine interchange. Use YAML for configs that people edit by hand, and if you must keep comments when you edit them, `ruamel.yaml` preserves them. Use TOML for tool settings, and CSV for tabular exports. When CSV data gets big, switch to pandas, as chapter 3.10 explains. For large datasets, use JSON Lines or Parquet.

Validate parsed data with a schema or pydantic, as chapters 2.28 and 3.4 describe. Handle `JSONDecodeError` and `YAMLError` with file and line context, because a bare parse error can leave you hunting through a thousand-line manifest. Never `eval` data. Watch for float precision, large integers, `NaN` and duplicate keys. For dates, use ISO 8601 with a timezone, parse with `datetime.fromisoformat` and `zoneinfo`, and store UTC.

#### Dates and times

Several tools cover time, and each suits a different question. Use `datetime.now(timezone.utc)` for aware datetimes, which carry their time zone and cannot be misread later. Use `time.monotonic()` to measure durations, because it is immune to clock changes. `time.time()` gives you the wall clock, and `time.perf_counter()` suits benchmarks. For time zones, use `zoneinfo.ZoneInfo("Europe/Berlin")`. You will also work with `timedelta`, `strftime/strptime` and `datetime.fromisoformat`. In infrastructure, avoid naive datetimes, and log in UTC.

Validate what you parse, and store timestamps in UTC.

### 6. Running external programs: `subprocess`

A cleanup script collects a file name from a directory listing and pastes it into a command string. The name contains a space, so the command quietly acts on the wrong file. A week later a hostname from a spreadsheet arrives with a semicolon in it, and the script runs two commands instead of one. Both bugs come from the same mistake: letting a shell parse something a program should have passed as a value.

`subprocess` is the standard Python module for starting another program. It gives you a way to pass arguments without a shell in the middle, to collect the output, and to put a limit on how long the child may run.

#### Safe defaults

```python
import subprocess, shlex

# Preferred: argument list, no shell, capture output, check status, set a timeout
result = subprocess.run(
    ["kubectl", "get", "nodes", "-o", "json"],
    capture_output=True,         # stdout=PIPE, stderr=PIPE
    text=True, encoding="utf-8", errors="replace",
    check=True,                  # raise CalledProcessError on non-zero exit
    timeout=30,                  # raise TimeoutExpired (and kill the child) if it runs too long
    env={**os.environ, "KUBECONFIG": "/etc/kubernetes/admin.conf"},
    cwd="/tmp",
)
nodes = json.loads(result.stdout)
```

Use a list of arguments, not one string with `shell=True`, whenever any part of the command comes from outside. Shell metacharacters such as `;`, `$()`, backticks, `&&`, quotes and globs turn a hostname or file name into command injection. A file called `gpu report.csv` becomes two arguments, and a hostname written by an attacker becomes a second command. If you must use a shell for pipelines or globbing, quote each dynamic part with `shlex.quote()`. Or build the pipeline in Python with `Popen` pipes.

With `check=True`, failures become exceptions. Handle `CalledProcessError`, which has `returncode`, `stdout`, `stderr` and `cmd`. Also handle `TimeoutExpired`, and `FileNotFoundError` for a missing command, or `PermissionError`.

`capture_output` buffers all output in memory, so stream the output instead when it is huge. Pass an explicit `env`, built as a copy of `os.environ` with your changes, rather than mutating the global environment. Clear any secrets the child does not need.

Always set `timeout`. For services and daemons, use `Popen` and manage the lifecycle yourself. Prefer machine-readable output, such as `-o json`, `--format=json`, `ip -j`, `lsblk -J` or `nvidia-smi --query-gpu=... --format=csv,noheader,nounits`, and parse it. Avoid scraping human-readable tables with regular expressions.

Use `input="data"` to send text to stdin. Set `stdin=subprocess.DEVNULL` so an interactive prompt cannot hang your script. Use `stdout=subprocess.DEVNULL` to discard output. For encoding, set `text=True` with an explicit `encoding`, or keep the output as bytes. The old name for `text` is `universal_newlines`.

#### Streaming, pipelines and process control

```python
# Stream output line by line (long-running command), still bounded by a deadline
import time
with subprocess.Popen(["ping", "-c", "5", "10.0.0.1"], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1) as p:
    deadline = time.monotonic() + 30
    for line in p.stdout:
        handle(line.rstrip())
        if time.monotonic() > deadline:
            p.kill(); break
    rc = p.wait()

# Pipeline without a shell:  dmesg | grep -i error | tail -20
p1 = subprocess.Popen(["dmesg"], stdout=subprocess.PIPE)
p2 = subprocess.Popen(["grep", "-i", "error"], stdin=p1.stdout, stdout=subprocess.PIPE)
p1.stdout.close()                       # allow p1 to receive SIGPIPE if p2 exits
p3 = subprocess.run(["tail", "-20"], stdin=p2.stdout, capture_output=True, text=True)

# Run in a new session/process group so you can kill the whole tree on timeout
p = subprocess.Popen(cmd, start_new_session=True)
os.killpg(os.getpgid(p.pid), signal.SIGTERM)
```

Deadlocks happen when the parent reads only `stdout` while the child fills the `stderr` pipe buffer. A pipe holds only so much, and the child blocks when it is full. Each side then waits for the other, and the job hangs with no error at all. You can avoid this with `communicate()`, with `capture_output=True`, by merging `stderr=STDOUT`, or with threads or `asyncio.create_subprocess_exec`, which chapter 3.6 covers.

Zombies appear when children are never reaped. A zombie is a finished child whose exit status nobody collected. `wait()` and `communicate()` reap children, and unreaped children linger as `<defunct>`.

A negative `returncode` means the child was killed by that signal. For example, `-9` means SIGKILL.

To find a program, `shutil.which("kubectl")` searches `PATH`. In privileged scripts, pin absolute paths and scrub `PATH`.

Security needs care too. Never run executable names that users control. Avoid `sudo` in scripts when you can run the whole script with the right capabilities. If you do use it, run `sudo -n` for non-interactive use, and restrict it with sudoers. Do not pass secrets on the command line, because `ps` shows them. Pass them through environment variables, stdin, or files with 0600 permissions.

For wrappers, write a small `run()` helper. It logs the command with secrets redacted, enforces the timeout and check, supports dry-run, and returns a typed result. Libraries such as `sh`, `plumbum`, `invoke`/`fabric` and `pyinfra` offer richer ergonomics. `paramiko`, `asyncssh` and `fabric` run commands over SSH, and `ansible-runner` runs Ansible.

```python
from dataclasses import dataclass

@dataclass(frozen=True)
class CmdResult:
    cmd: tuple[str, ...]
    rc: int
    out: str
    err: str

def run(cmd: list[str], *, dry_run=False, timeout=60, check=True, **kw) -> CmdResult:
    log.info("exec: %s", shlex.join(cmd))
    if dry_run:
        return CmdResult(tuple(cmd), 0, "", "")
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, **kw)
    except subprocess.TimeoutExpired as exc:
        raise OpsError(f"timeout after {timeout}s: {shlex.join(cmd)}") from exc
    except FileNotFoundError as exc:
        raise OpsError(f"command not found: {cmd[0]}") from exc
    if check and p.returncode != 0:
        raise OpsError(f"{shlex.join(cmd)} exited {p.returncode}: {p.stderr.strip()[:500]}")
    return CmdResult(tuple(cmd), p.returncode, p.stdout, p.stderr)
```

#### Avoid shelling out when Python can do it

Where Python has a library, prefer it to parsing command output. Use `socket` and `ipaddress` for networking, and `psutil` for processes, CPU, memory, disks and network counters. `os.statvfs` and `shutil.disk_usage` report disk space. `platform` and `pwd/grp` answer system questions. For devices and networking, `pyudev` and `netifaces` or `pyroute2` (netlink) help. The `docker` and `kubernetes` clients cover container platforms, while `boto3` and `paramiko` cover cloud and remote work. For GPUs, use NVML bindings such as `pynvml` or `nvidia-ml-py` instead of scraping `nvidia-smi`. Chapter 3.8 covers exporters.

A library call returns values, and its failure modes are documented. A parsed table of text can change shape without warning. Give every subprocess a timeout and an argument list, and check its return code.

### 7. Interacting with the operating system

A script works when you run it by hand, then fails at 2 a.m. under cron. The Python is different, the `PATH` is shorter, the current directory is `/`, and there is no terminal to print to. The script itself did not change. The world around it did.

This section shows how a Python program can read that world: its environment, its arguments, its own identity, and the kernel's view of the machine through `/proc` and `/sys`.

#### Environment, arguments, process info

```python
import os, sys, platform, socket, getpass, pwd, resource
os.environ.get("HOME"); os.environ["X"] = "1"; os.getenv("X", "default"); os.environ.copy()
sys.argv; sys.executable; sys.platform; platform.node(); platform.machine(); platform.release()
os.getpid(); os.getppid(); os.getuid(); os.geteuid(); os.cpu_count(); len(os.sched_getaffinity(0))      # usable CPUs (respects cgroups/affinity better than cpu_count)
socket.gethostname(); socket.getfqdn(); pwd.getpwuid(os.getuid()).pw_name
resource.getrlimit(resource.RLIMIT_NOFILE); resource.setrlimit(resource.RLIMIT_NOFILE, (65536, 65536))
os.nice(5); os.sched_setaffinity(0, {0, 1}); os.setsid()      # Linux process control
```

For command-line arguments, use `argparse`, which chapter 3.8 covers in full. Do not parse `sys.argv` by hand. Put configuration and secrets in environment variables, which systemd or Kubernetes can inject. Never log them wholesale, because a log is copied to places the environment never reaches.

#### `/proc`, `/sys`, `psutil`

```python
import psutil
psutil.cpu_percent(interval=1, percpu=True); psutil.virtual_memory()._asdict(); psutil.disk_usage("/"); psutil.net_io_counters(pernic=True)
for p in psutil.process_iter(["pid", "name", "cmdline", "cpu_percent", "memory_info"]): ...
psutil.Process(pid).children(recursive=True); psutil.Process(pid).terminate()
psutil.sensors_temperatures(); psutil.boot_time()
open("/proc/meminfo").read(); Path("/sys/class/net/eth0/speed").read_text(); Path("/proc/loadavg").read_text().split()
```

Reading `/proc` and `/sys` directly is cheap, and it needs no extra dependency. The values come back as text. Files can vanish when a process exits, so handle `FileNotFoundError` and `ProcessLookupError`. Containers see namespaced and cgroup-limited views, such as `/sys/fs/cgroup/...`. In that case, `psutil` totals may show the host rather than your limit, and a script can believe it has far more memory than it may use.

#### Signals and graceful shutdown

```python
import signal, threading

stop = threading.Event()
def handle(signum, frame):
    log.warning("received %s, shutting down", signal.Signals(signum).name)
    stop.set()
signal.signal(signal.SIGTERM, handle)        # Kubernetes/systemd stop
signal.signal(signal.SIGINT, handle)         # Ctrl-C
signal.signal(signal.SIGHUP, lambda *_: reload_config())       # reload convention
signal.signal(signal.SIGPIPE, signal.SIG_DFL)                  # let 'script | head' end quietly
while not stop.is_set():
    do_work()
    stop.wait(5)                              # interruptible sleep
cleanup()
```

Signal handlers run in the main thread, between bytecode instructions. Keep them tiny, for example by setting a flag, and do the real work in the main loop. A handler that opens a file or waits on the network can be interrupted in the middle of its own work. You cannot handle `SIGKILL` or `SIGSTOP`.

Kubernetes sends `SIGTERM`, waits for `terminationGracePeriodSeconds`, and then sends `SIGKILL`. Use that grace period to finish in-flight work and checkpoint.

Inside a container, Python running as PID 1 does not reap zombies or forward signals by default. Use `tini` or `--init`, or `exec` the process from a shell wrapper.

`atexit.register(fn)` runs on normal exit, but not on `SIGKILL` or `os._exit`. For hangs, `faulthandler.enable()` dumps tracebacks on crashes. Combined with `faulthandler.register`, it also dumps them when you send `kill -SIGUSR1`.

#### Network and system helpers

`socket` covers TCP and UDP clients and servers, `getaddrinfo`, and timeouts such as `sock.settimeout(5)`. A connect check looks like `socket.create_connection((host, port), timeout=3)`. `ipaddress` parses addresses and networks, works out subnets, and checks containment. `ssl` and `urllib.request` handle HTTP without extra dependencies, while `requests` and `httpx` are covered in chapter 3.7. For multiplexing, use `select` and `selectors`. `datetime`, `uuid`, `secrets` (for tokens), `hashlib`, `hmac` and `getpass` complete the list. For password hashing, the chapter points to `bcrypt` and `argon2-cffi`.

### 8. A template for robust operational scripts

The pieces from this chapter only pay off when they are assembled into one shape. The script below drains Kubernetes nodes by label, and it is short enough to read in one sitting. Every technique it uses has already appeared above.

```python
#!/usr/bin/env python3
"""drain_nodes: cordon and drain Kubernetes nodes matching a label, safely and idempotently."""
from __future__ import annotations
import argparse, json, logging, shlex, signal, subprocess, sys, threading
from dataclasses import dataclass

log = logging.getLogger("drain_nodes")
stop = threading.Event()

class OpsError(Exception): ...

@dataclass
class Result:
    node: str
    ok: bool
    detail: str = ""

def kubectl(*args, dry_run=False, timeout=120):
    cmd = ["kubectl", *args]
    log.info("exec: %s", shlex.join(cmd))
    if dry_run and args[0] in {"drain", "cordon", "uncordon", "delete"}:
        return ""
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, check=True)
    except subprocess.CalledProcessError as exc:
        raise OpsError(f"{shlex.join(cmd)}: {exc.stderr.strip()}") from exc
    except subprocess.TimeoutExpired as exc:
        raise OpsError(f"timeout: {shlex.join(cmd)}") from exc
    return p.stdout

def select_nodes(selector):
    out = kubectl("get", "nodes", "-l", selector, "-o", "json")
    return [i["metadata"]["name"] for i in json.loads(out)["items"]]

def drain(node, *, dry_run):
    if stop.is_set(): return Result(node, False, "interrupted")
    try:
        kubectl("cordon", node, dry_run=dry_run)                       # idempotent
        kubectl("drain", node, "--ignore-daemonsets", "--delete-emptydir-data", "--timeout=300s", dry_run=dry_run)
        return Result(node, True)
    except OpsError as exc:
        return Result(node, False, str(exc))

def parse_args(argv):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--selector", required=True, help="label selector, e.g. pool=gpu-a")
    ap.add_argument("--max-failures", type=int, default=0)
    ap.add_argument("--dry-run", action="store_true", help="show what would be done")
    ap.add_argument("-v", "--verbose", action="count", default=0)
    return ap.parse_args(argv)

def main(argv=None):
    args = parse_args(argv)
    logging.basicConfig(level=[logging.WARNING, logging.INFO, logging.DEBUG][min(args.verbose, 2)], format="%(asctime)s %(levelname)s %(message)s", stream=sys.stderr)
    signal.signal(signal.SIGINT, lambda *_: stop.set()); signal.signal(signal.SIGTERM, lambda *_: stop.set())
    try:
        nodes = select_nodes(args.selector)
    except OpsError as exc:
        log.error("%s", exc); return 2
    if not nodes:
        log.warning("no nodes match %r", args.selector); return 0
    results = []
    for n in nodes:                                                    # sequential for safety (rolling): parallelise cautiously
        r = drain(n, dry_run=args.dry_run); results.append(r)
        log.info("%s: %s %s", n, "ok" if r.ok else "FAILED", r.detail)
        if sum(not x.ok for x in results) > args.max_failures: break
    failed = [r for r in results if not r.ok]
    print(json.dumps({"drained": [r.node for r in results if r.ok], "failed": [vars(r) for r in failed]}, indent=2))
    return 1 if failed else 0

if __name__ == "__main__":
    raise SystemExit(main())
```

This template shows several qualities worth copying. A single `main()` returns the exit code, and `--dry-run` lets you preview the work. Each step is idempotent, so a second run does no harm, and each node is isolated from the others, with a failure budget that stops the run. Every subprocess has a timeout. Logs go to stderr, while machine-readable results go to stdout. The script handles interrupts gracefully and uses no shell. Its error messages include the command and its stderr, and it is built from small, testable functions.

Read it as a checklist for your own scripts. When one of the qualities is missing, ask whether the omission was deliberate.

### 10. Common mistakes

A cleanup script runs twice because its lock was checked before it was taken, and the second run deletes the checkpoint the first one was writing. A log file is empty because the process died before its buffer reached the disk. By now you have met most of these failures as stories, and the stories repeat across teams. The list below is the short version.

Many of these mistakes come from exception handling that is too broad or too silent. Avoid bare `except` and `except Exception: pass`. If you catch too much around too much code, you lose tracebacks and hide bugs.

Files cause their own problems. Writing a file in place leads to partial writes. You should not declare success before an `fsync`, and exists-then-create checks leave gaps. Open files with an explicit `encoding=`, and do not mix bytes and str.

Subprocess calls need the same care. Using `shell=True` with interpolated input is risky, and so are missing timeouts, ignored return codes, parsing human-formatted output and secrets in command lines. Capturing huge output in memory, pipe deadlocks and unreaped children also cause trouble. Avoid `os.system`, `os.popen` and the deprecated `commands` module.

Global state is easy to break. Mutating `os.environ` or `os.chdir` inside a library affects every caller, and assuming the current directory is fragile.

Scripts should be safe to re-run, so that a second attempt after a failure is boring. Check that yours have a dry-run mode, a lock against overlapping runs, and UTC timestamps rather than naive ones.

Signals catch many people out. Keep heavy work out of signal handlers, and do not ignore SIGTERM in containers.

Finally, validate paths before you extract untrusted tar or zip archives, and never use `yaml.load` or `pickle` on data from the network.

### 11. Interview angles

In an interview, a question about `try` is usually a question about taste: how much do you catch, and where do you catch it? The questions below are the ones you are most likely to hear. Try to answer each one out loud, in your own words. The ones that begin with a broken script are the ones that reveal real experience.

- "What's the difference between `try/except/else/finally`? When use `else`?"
- "Why shouldn't you use a bare `except`? What does `raise ... from` do?"
- "How do you write a file atomically? Why `os.replace` and why same directory?"
- "How do you run a command safely from Python? What's wrong with `shell=True`?"
- "How would you avoid deadlocks when reading a subprocess's stdout and stderr?"
- "A script works interactively but not under cron/systemd. What could differ?" (PATH, env, cwd, locale, TTY, umask, user, HOME, signals.)
- "How do you handle SIGTERM in a container?"
- "How would you make an operational script safe to re-run, and safe to run concurrently?"
- "Explain text vs bytes and the failure modes of encodings."
- "How would you process a 50 GB file safely?"

### Checkpoint questions (20)

<details>
<summary>1. In a `try / except / else / finally` statement, when does `else:` run versus `finally:`, and why should the `try:` block be kept as small as possible (*Learning Python*, chapters 33 and 34)?</summary>

- **`else:`** runs **only if no exception was raised** in the `try:` block. It also skips the `except:` clauses. Keep only the statement that can raise the expected exception inside `try:`, and put follow-up work in `else:`. That way `except:` cannot catch unrelated bugs from the follow-up code.
- **`finally:`** runs **on every exit path**. That covers success, a caught exception, an uncaught exception that unwinds the stack, and a `return`, `break` or `continue`. It is the right place for deterministic cleanup, alongside `with`.
</details>

<details>
<summary>2. Why should you never use a bare `except:` (`exiter.py`), and what happens to `X` after `except Exception as X:` exits (*Learning Python*, chapters 34 and 36)?</summary>

- **Bare `except:` traps:** It catches `SystemExit`, which `sys.exit(62)` raises. It also catches `KeyboardInterrupt` (Ctrl-C) and `GeneratorExit`. These inherit directly from **`BaseException`**, not from `Exception`, so that `except Exception:` lets the program exit cleanly. A bare `except:` swallows `sys.exit()` and Ctrl-C, and it also hides typos such as `NameError` from `myditctionary`.
- **`except Exception as X:` unbinding rule:** When the `except` block exits, Python runs **`del X`**, even if `X = 99` existed before the `try`. The reason is that `X.__traceback__` references the stack frames and their local variables. Keeping `X` bound would form a reference cycle that delays garbage collection. If you need the exception later, save it with `saveit = X` inside the handler.
</details>

<details>
<summary>3. How do `raise NewError(...) from exc`, `raise ... from None`, and bare `raise` work (*Learning Python*, chapter 34)?</summary>

- **Bare `raise`** inside an `except` handler re-raises the active exception and keeps its original traceback. You can read it with `sys.exception()` or `sys.exc_info()`.
- **`raise ConfigError("...") from exc`** sets **`__cause__`** on the new exception, and the output then reads `The above exception was the direct cause of the following exception`. This translates a low-level `FileNotFoundError` into a domain error without losing the root cause.
- **`raise ConfigError("...") from None`** sets `__suppress_context__ = True`. That hides the chained traceback when the low-level exception is only noise.
</details>

<details>
<summary>4. Why should library exceptions form a class hierarchy (`NumErr -> Divzero, Oflow, Uflow`) and store structured attributes (`FormatError`), and why are `assert` statements unsuitable for input validation (*Learning Python*, chapters 34 and 35)?</summary>

- **Exception hierarchies:** When all library exceptions inherit from a common base class, such as `class NumErr(Exception)` or `class OpsError(Exception)`, callers can write `except OpsError:`. That catches new subclasses added in later releases, without changing their `try` statements. Defining `__init__(self, line, file)` on `FormatError` attaches structured fields, `exc.line` and `exc.file`, so callers do not have to parse error strings.
- **`assert` statements (`asserter.py`):** Python compiles them into `if __debug__: if not test: raise AssertionError(msg)`. Running Python with **`python -O`** sets `__debug__ = False` and strips every `assert` from the bytecode. Production input and security checks must therefore use explicit `if` tests that raise `ValueError` or `OpsError`.
</details>

<details>
<summary>5. How do Python 3.11+ `ExceptionGroup` and `except*` differ from a standard `try / except` (*Learning Python*, chapter 35)?</summary>

In a standard `try`, at most **one** `except` clause runs for each raised exception. An `ExceptionGroup` behaves differently. Take `ExceptionGroup("msg", [IndexError(), TypeError(1), TypeError(2)])`, which concurrent tasks in `asyncio.TaskGroup` can raise. Python checks **every matching `except*` clause in turn**. `except* IndexError as E:` receives an `ExceptionGroup` holding `(IndexError(),)`. Then `except* TypeError as E:` receives an `ExceptionGroup` holding `(TypeError(1), TypeError(2))`. Any unhandled sub-exceptions move upward in a new `ExceptionGroup`.
</details>

<details>
<summary>6. How do `LookingGlass` (`__enter__`/`__exit__`), `@contextlib.contextmanager`, and `contextlib.ExitStack` work (*Fluent Python*, chapter 18)?</summary>

- **Class context manager (`LookingGlass`):** `__enter__(self)` sets up state and returns the object bound to `as what`, here `'JABBERWOCKY'`. `__exit__(self, exc_type, exc_val, exc_tb)` restores state, and it returns `True` only when it intentionally suppresses the exception.
- **`@contextmanager` generator (`looking_glass`):** Everything before `yield val` runs on entry, and `val` goes to `as what`. If the `with` block raises, Python throws that exception into the generator at the `yield`, through `gen.throw(exc)`. So the cleanup after `yield` must sit inside a `finally:` block.
- **`contextlib.ExitStack`:** It manages a dynamic number of context managers, such as `[stack.enter_context(open(p)) for p in paths]`, and unwinds them in reverse (LIFO) order.
</details>

<details>
<summary>7. What are the conventional POSIX exit codes for operational scripts, and how should a top-level `main()` structure its error handling?</summary>

- **`0`** means success.
- **`1`** means a general operational failure, or an unhandled runtime failure.
- **`2`** means a CLI usage or configuration error, which is the `argparse` default.
- **`126` and `127`** mean the command was found but is not executable, or was not found.
- **`128 + N`** means the process was terminated by signal `N`. So **`130`** is `SIGINT` (`128 + 2`), and **`143`** is `SIGTERM` (`128 + 15`).

A clean `main(argv=None) -> int` catches expected `OpsError`s, logs a concise message to `stderr`, and returns `2`. It catches `KeyboardInterrupt`, logs a warning, and returns `130`. It catches other `Exception`s with `log.exception(...)`, which records the full traceback, and returns `1`. The script then runs through `if __name__ == "__main__": raise SystemExit(main())`.
</details>

<details>
<summary>8. Why should operational scripts log to `sys.stderr` using `%s` lazy formatting, and why should libraries use `NullHandler`?</summary>

- **`sys.stderr` versus `sys.stdout`:** Diagnostic logs go to `stderr`, which keeps `stdout` clean for machine-readable data such as JSON or CSV when the output is piped, as in `myops --json | jq .`. systemd and container runtimes capture `stderr` into the journal or the log collector.
- **`%s` lazy formatting:** `log.debug("polling %s", host)` formats the string only when DEBUG logging is enabled. If you write an f-string, as in `log.debug(f"polling {host}")`, you pay the formatting cost on every call, even when the message is discarded.
- **Libraries and applications:** Libraries call `logging.getLogger(__name__).addHandler(logging.NullHandler())`, and they never configure global handlers or levels. Only the application entry point configures root handlers and formatters.
</details>

<details>
<summary>9. Explain the difference between `f.flush()` and `os.fsync(f.fileno())`, and walk through the `atomic_write` pattern.</summary>

- **`f.flush()`** copies data from Python's user-space `BufferedWriter` into the OS kernel page cache. A power loss or kernel crash can still lose that data.
- **`os.fsync(f.fileno())`** tells the kernel to flush those dirty pages to physical disk or NVMe media.

If you need to update a config or state file atomically (`atomic_write`), so readers never see a half-written file, follow these steps.

1. Create a temp file **in the same directory (`dir=path.parent`)** with `tempfile.mkstemp`. This keeps it on the same filesystem mount.
2. Write the content, call `f.flush()`, and call `os.fsync(f.fileno())`.
3. Set the permissions with `os.chmod(tmp, mode)`, then call **`os.replace(tmp, path)`**, which is an atomic POSIX `rename(2)` syscall.
4. Call `os.fsync()` on the parent directory file descriptor, to persist the directory entry update.
</details>

<details>
<summary>10. How do you prevent TOCTOU file races and overlapping script executions (`open(..., "x")` and `fcntl.flock`)?</summary>

- **Avoiding TOCTOU (Time-of-Check to Time-of-Use):** You should not check `if not os.path.exists(p)` and then open the file. Open it with **`open(p, "x", encoding="utf-8")`** instead, or with `os.open(p, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)` for secret files. The open fails atomically with `FileExistsError` if another process created the file first.
- **Preventing overlapping cron or systemd runs:** Open a lock file such as `/run/myops.lock`, and take a non-blocking exclusive advisory lock with **`fcntl.flock(lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)`**. If another instance holds the lock, `flock` raises `BlockingIOError` right away. If the holder crashes, the kernel releases the lock when its file descriptors close.
</details>

<details>
<summary>11. Compare `str`, `bytes`, and `bytearray`, and explain why `'AÄBèC'` has `len == 5`, 7 UTF-8 bytes, and 5 Latin-1 bytes (*Learning Python*, chapter 37, and *Fluent Python*, chapter 4).</summary>

- **`str`** is an immutable sequence of Unicode code points. `'AÄBèC'` has 5 code points: `'A'`, `'Ä'`, `'B'`, `'è'` and `'C'`.
- **`bytes`** is immutable, and **`bytearray`** is mutable. Both are sequences of 8-bit integers, from `0..255`.

In **UTF-8**, a variable-length encoding that uses 1 to 4 bytes per code point, the ASCII characters `'A'`, `'B'` and `'C'` take one byte each. `'Ä'` (`U+00C4`) and `'è'` (`U+00E8`) take two bytes each. The total is **7 bytes**, `b'A\xc3\x84B\xc3\xa8C'`. In **Latin-1**, also called `iso-8859-1`, every code point from `0..255` maps to one byte, so the total is 5 bytes, `b'A\xc4B\xe8C'`.
</details>

<details>
<summary>12. What four default encodings exist in Python, and why should you set `PYTHONUTF8=1` and pass `encoding="utf-8"` explicitly (*Learning Python*, chapter 37, and *Fluent Python*, chapter 4)?</summary>

1. `sys.getdefaultencoding()`, which is used by `str.encode()` and `bytes.decode()`, and returns `'utf-8'`.
2. `locale.getpreferredencoding(False)`, the default for **`open()`** when `encoding=` is omitted. In minimal Linux containers with `LANG=C` or `POSIX`, or on Windows where it is `cp1252`, leaving out `encoding="utf-8"` makes `open()` fail or corrupt non-ASCII text.
3. `sys.stdout.encoding` and `sys.stderr.encoding`, which `print()` uses. `PYTHONIOENCODING` can override them.
4. `sys.getfilesystemencoding()`, which encodes and decodes OS filenames, through `os.fsencode` and `os.fsdecode`.

Setting **`PYTHONUTF8=1`**, or `-X utf8`, forces UTF-8 across all the locale-dependent defaults.
</details>

<details>
<summary>13. How do Unicode normalization (`NFC` vs `NFD` vs `NFKC`), `.casefold()`, `shave_marks_latin()`, and `errors="surrogateescape"` work (*Fluent Python*, chapter 4)?</summary>

- **`unicodedata.normalize('NFC', s)`** composes base characters and combining marks into the canonical precomposed form, so `'caf\u00e9'` and `'cafe\u0301'` compare equal. `'NFD'` decomposes instead. `'NFKC'` and `'NFKD'` also convert compatibility characters such as `'½'` to `'1⁄2'`, which helps with search indexing.
- **`s.casefold()`** gives aggressive lowercase conversion for caseless matching, as in `'Straße'.casefold() == 'strasse'`.
- **`shave_marks_latin(txt)`** decomposes to `'NFD'`, strips `unicodedata.combining(c)` marks only after ASCII letters, and recomposes to `'NFC'`.
- **`errors="surrogateescape"`**, from PEP 383, maps undecodable bytes `0x80..0xFF` to lone surrogate code points `U+DC80..U+DCFF` on decode, and back to the exact original bytes on encode. Python can therefore read, change and return broken POSIX filenames without crashing.
</details>

<details>
<summary>14. How do `struct.pack('>i4sh', 7, b'code', 8)` and `r'\d+'` vs. `rb'\d+'` work (*Learning Python*, chapter 37, and *Fluent Python*, chapter 4)?</summary>

- **`struct.pack('>i4sh', 7, b'code', 8)`** packs values into binary `bytes`, following the format string. `>` means big-endian, which is the network order. `i` is a 4-byte signed int, here `\x00\x00\x00\x07`. `4s` is 4 raw bytes, `b'code'`. `h` is a 2-byte signed short, `\x00\x08`. The result is the 10-byte sequence `b'\x00\x00\x00\x07code\x00\x08'`, and `struct.unpack('>i4sh', B)` unpacks it back to `(7, b'code', 8)`.
- **`str` versus `bytes` regexes** (`ramanujan.py`): `re.compile(r'\d+')` matches all Unicode decimal digits, including Tamil digits. `re.compile(rb'\d+')` matches only the ASCII digits `0..9`.
</details>

<details>
<summary>15. What are the critical safety and portability rules when parsing JSON, YAML, TOML, CSV, and tar archives in Python?</summary>

- **YAML:** Always use **`yaml.safe_load()`**, and `yaml.safe_load_all()` for multi-document Kubernetes manifests. Never call `yaml.load()` on untrusted input, because it can instantiate arbitrary Python objects and run code.
- **CSV:** Pass **`newline=""`** to `open()`, so the `csv` module handles embedded newlines inside quoted fields correctly. Use `encoding="utf-8-sig"` for CSVs exported from Excel, which may start with a UTF-8 BOM.
- **JSON and JSON Lines (`.jsonl`):** Stream large event logs one line at a time, with `for line in f: json.loads(line)`.
- **TOML:** Use the standard library's `tomllib.loads()`. It is available in Python 3.11 and later, and it is read-only.
- **`tarfile`:** Pass **`filter="data"`** (Python 3.12 or later), or validate the member paths before `extractall()`, to prevent `../` directory-traversal attacks.
</details>

<details>
<summary>16. Why must `subprocess.run` use an argument list instead of `shell=True`, and what do `check=True`, `timeout=30`, and `stdin=subprocess.DEVNULL` do?</summary>

When you pass a list such as `["kubectl", "get", "node", host]`, Python calls `execve(2)` directly, without a shell. Shell metacharacters in `host`, such as `; rm -rf /`, `$(...)` or backticks, stay literal argument strings and are never executed as commands.

- **`check=True`** raises `subprocess.CalledProcessError` when the command exits non-zero. The exception carries `.returncode`, `.stdout`, `.stderr` and `.cmd`.
- **`timeout=30`** kills the child and raises `subprocess.TimeoutExpired` if the command does not finish within 30 seconds.
- **`stdin=subprocess.DEVNULL`** closes standard input right away. If a child tool unexpectedly prompts for confirmation, it fails fast, instead of hanging an unattended cron or CI job.
</details>

<details>
<summary>17. What causes a `subprocess.Popen` pipe deadlock, how do you build a shell-free pipeline, and how do you kill an entire subprocess tree on timeout?</summary>

- **Pipe deadlock:** Suppose you start a child with `stdout=PIPE, stderr=PIPE`, and read `p.stdout.read()` to the end. If the child writes enough to `stderr` to fill the OS pipe buffer, which is about 64 KB, the child blocks while the parent waits for `stdout` to reach EOF. Fix it with **`p.communicate(timeout=...)`**, with `subprocess.run(..., capture_output=True)`, or by merging `stderr=subprocess.STDOUT`.
- **Shell-free pipeline (`p1 | p2`):** Wire `p2 = Popen(cmd2, stdin=p1.stdout, stdout=PIPE)`, then immediately call **`p1.stdout.close()`** in the parent. That lets `p1` receive `SIGPIPE` if `p2` exits early.
- **Killing a process tree:** Start the child with **`start_new_session=True`**, which creates a new process group whose PGID equals `p.pid`. On timeout, call **`os.killpg(os.getpgid(p.pid), signal.SIGTERM)`**, so grandchild processes do not survive as orphans.
</details>

<details>
<summary>18. How should a long-running Python daemon handle `SIGTERM`, `SIGINT`, `SIGHUP`, and `SIGPIPE`, and why does PID 1 in a container need `--init` / `tini`?</summary>

- **Keep signal handlers minimal:** Inside `def handle(signum, frame):`, set a `threading.Event` flag with `stop.set()`. Let the main loop finish its current unit of work, checkpoint its state, and exit cleanly within Kubernetes's `terminationGracePeriodSeconds`, before `SIGKILL` arrives. Use `SIGHUP` to reload the config. Set `signal.signal(signal.SIGPIPE, signal.SIG_DFL)`, so piping output into `head` exits quietly without a `BrokenPipeError` traceback.
- **PID 1 in containers:** On Linux, PID 1 has two special kernel responsibilities. It reaps orphaned zombie processes, and it must register its own signal handlers, because the kernel ignores default `SIGTERM` delivery to PID 1 when no handler is installed. Running under **`tini` or `docker run --init`**, or installing explicit `SIGTERM` and `SIGINT` handlers and reaping children, prevents zombie buildup and hung `docker stop` or pod termination.
</details>

<details>
<summary>19. Why should you use `len(os.sched_getaffinity(0))` instead of `os.cpu_count()` and `time.monotonic()` instead of `time.time()` in infrastructure scripts?</summary>

- **`len(os.sched_getaffinity(0))` versus `os.cpu_count()`:** `os.cpu_count()` returns the total physical or logical CPUs on the host, for example `128`. `os.sched_getaffinity(0)` returns the CPUs the current process may actually run on, under Linux `taskset`, Slurm or Kubernetes CPU pinning.
- **`time.monotonic()` versus `time.time()`:** `time.time()` reads the wall clock, which can jump backward or forward when NTP (`chronyd`) steps the clock. **`time.monotonic()`** always moves forward, so it is essential for timeouts, retry backoffs and latency measurements.
</details>

<details>
<summary>20. What design properties make an operational script (such as `drain_nodes`) safe for production use at 3 a.m.?</summary>

1. **Idempotency:** You can re-run the script on a node that is already cordoned or drained, and it succeeds without side effects.
2. **`--dry-run` mode:** Logs every destructive command with `shlex.join(cmd)`, without changing cluster state.
3. **Per-item error isolation and a failure budget (`--max-failures`):** Records a `Result(node, ok, detail)` for each node. It stops once failures exceed the budget, rather than crashing mid-loop with unlogged state.
4. **Bounded timeouts on every external call** (`timeout=120`) and **graceful `SIGTERM` and `SIGINT` interruption** (`stop.is_set()`).
5. **Clean stream separation and exit codes:** A structured JSON summary goes to `stdout`, and logs go to `stderr`. The exit code is `0` when everything succeeds, `1` for a node failure, `2` for a config or CLI error, and `130` when the run is interrupted.
</details>

## 3.6 Concurrency: threads, processes and asyncio

### 1. Concepts

Imagine a script on your team that must poll many endpoints while also crunching numbers on the same machine. The polling spends its life waiting. The crunching spends its life computing. Before you pick a model, you need to know which of those two things dominates, because the two situations call for different tools. The terms below name the difference.

**Concurrency** means structuring a program so that several tasks make progress in overlapping time periods. Rob Pike defined it as "dealing with lots of things at once". **Parallelism** means running several computations at the same moment on several cores, or "doing lots of things at once". The two are not the same: one core can interleave tasks, so you can have concurrency without parallelism.

**I/O-bound** work spends its time waiting for the network, disks, subprocesses or a sleep. Concurrency helps here even on one core, because the waits overlap. **CPU-bound** work spends its time computing. Only parallelism across cores, or faster code such as native libraries, speeds it up.

Two measures come up constantly, and they answer different questions. Latency is how long one item takes, and throughput is how many items you get through in a given time. Amdahl's law states that speed-up is limited by the serial fraction of the work. Overheads such as thread creation, context switches and serialisation between processes can exceed the gains for small tasks.

One habit will save you more debugging time than any API detail. Shared state is the enemy of concurrent code. The more tasks share mutable data, the more locks, races and bugs you get. Prefer **message passing** through queues, immutable data and per-task state.

#### The Global Interpreter Lock

Here is the mistake to clear up first, because almost everyone makes it once. A colleague wraps a slow number-crunching script in four threads and watches it get slower, not faster. The explanation is a lock inside the interpreter.

CPython, the reference implementation of Python, has a **GIL**. A mutex is a lock that only one thread may hold at a time. This mutex lets only one thread execute Python bytecode at a time within a process. The lock keeps memory management simple, because reference counting is not thread-safe without it, and it keeps C extensions simpler to write. Three consequences follow from it.

First, threads do not speed up pure-Python CPU-bound code. They can even slow it down through contention and switching.

Second, the GIL is released during blocking I/O, such as socket calls, file reads, `time.sleep` and subprocess waits. Many C extensions also release it during long computations, including NumPy, hashlib on large buffers, compression, regex in some cases, PyTorch ops, `zlib` and `bz2`. Threads therefore do speed up I/O-bound code and work that is heavy on native code.

Third, individual bytecode operations are atomic-ish, but compound operations are not thread-safe. `x += 1` and a check-then-act on a dict can still race. The GIL does not remove the need for locks.

Since Python 3.2, contributed by Antoine Pitrou, the interpreter switches threads on a time slice. A time slice is the short turn one thread gets before the interpreter pauses it and hands the CPU to another. That interval is `sys.getswitchinterval()`, which defaults to `0.005`s, or `5 ms`.

#### Choosing a model

The table is a lookup, not a sermon. Find your workload in the first column and read across to the model that fits it. Notice that blocking libraries point you toward threads, while async libraries point you toward asyncio.

| Workload | Best fit | Why |
|---|---|---|
| Many network calls / API polls / SSH sessions (hundreds to thousands) | **asyncio** (with async libraries), or threads (simpler with blocking libraries) | Waiting dominates; lightweight tasks |
| Moderate fan-out with blocking libraries (`requests`, `paramiko`, `boto3`) | **ThreadPoolExecutor** | Easy; GIL released on I/O; pool size 10 to 200 |
| CPU-bound pure Python (parsing, hashing many small items, simulation) | **ProcessPoolExecutor / multiprocessing** | Separate GIL per process; use cores |
| CPU-bound numeric | NumPy/pandas/PyTorch/Numba (vectorised, releases GIL) or processes | Native speed |
| Mixed: async server + blocking calls / CPU work | asyncio + `to_thread` / process pool | Keep the loop free |
| Long-running background work in a web service | Task queues (Celery, RQ, Dramatiq, Arq, Kubernetes Jobs) | Isolation, retries, scaling |
| Distributed compute across nodes | Ray, Dask, MPI (`mpi4py`), Slurm arrays, Kubernetes | Beyond one machine |
| Simple one-off parallelism | Shell (`xargs -P`, GNU `parallel`) | Sometimes the right answer |

Size your pools with a few simple rules. For threads that do I/O, match the concurrency the remote system can tolerate, not the largest number you can start. For processes that do CPU work, use the number of cores, which you can read with `os.cpu_count()` or `len(os.sched_getaffinity(0))`, or the cgroup CPU limit when you run in a container. For asyncio, cap concurrency with a semaphore at what the target and your sockets can sustain. A semaphore is a counter that lets at most that many tasks hold it at once.

Always apply **bounded concurrency**. Unbounded fan-out overwhelms the targets, for example as a thundering herd on a BMC network or an API, where every client arrives at once. It also exhausts your own file descriptors and memory. Set the limit before you write the loop, because the limit is what keeps the fan-out safe.

### 2. Threads

Threads are the easiest model to reach for, and for the right jobs they are the right one. Picture the 800-node health check from the exercises: a blocking `requests` call per node, run one after another. Each call spends most of its life waiting for the network while the CPU sits idle. Threads let those waits overlap, and your code barely changes.

#### Basics

Start with the simplest case: five threads that each wait and then report. The code joins them with a timeout, so a stuck thread shows up instead of freezing your script.

```python
import threading, time

def worker(name, delay):
    time.sleep(delay)                              # releases the GIL
    print(f"{name} done")

threads = [threading.Thread(target=worker, args=(f"t{i}", 1), name=f"worker-{i}", daemon=True) for i in range(5)]
for t in threads: t.start()
for t in threads: t.join(timeout=10)               # wait; join with timeout so you can detect stuck threads
print(threading.active_count(), threading.current_thread().name)
```

A daemon thread is a background thread the interpreter kills abruptly when it exits, with no cleanup. Use daemon threads only for background chores you can afford to drop. Non-daemon threads keep the process alive until they finish.

An exception raised inside a thread does not reach the main thread. The thread prints a traceback and ends. Capture the error with executors and futures, or set `threading.excepthook`.

No code can kill a thread from outside. Design cooperative cancellation instead: give the workers a `threading.Event` to check, and bound every blocking call with a socket timeout or `queue.get(timeout=)`. Use `threading.local()` for state that belongs to one thread, and `contextvars` for context that follows tasks and threads.

#### Synchronisation primitives

Threads share memory, and sharing is where the bugs are born. So you need tools to coordinate them. The table lists each primitive and what it is for. Notice that `Lock` guards data, while `Event` and `Condition` signal between threads.

| Primitive | Purpose |
|---|---|
| `Lock` | Mutual exclusion; use `with lock:` |
| `RLock` | Re-entrant lock (same thread may acquire repeatedly) |
| `Event` | One-bit flag: `set`, `clear`, `wait(timeout)`; shutdown signals |
| `Condition` | Wait for a condition under a lock; `notify`, `wait_for(predicate)` |
| `Semaphore` / `BoundedSemaphore` | Limit concurrent access to N resources (connection limits) |
| `Barrier` | Rendezvous N threads |
| `Timer` | Run a function after a delay |
| `queue.Queue` / `LifoQueue` / `PriorityQueue` / `SimpleQueue` | Thread-safe FIFO/LIFO/priority; `maxsize` bounds; `task_done`/`join` |

Here is why the lock matters. Without it, two threads can interleave the load, add and store steps of `counter += 1` and lose an update.

```python
import threading
counter = 0
lock = threading.Lock()
def incr(n):
    global counter
    for _ in range(n):
        with lock:                    # without the lock, 'counter += 1' (load, add, store) can lose updates
            counter += 1
```

The `with lock:` block makes those steps one protected unit, so no update disappears.

Shared state brings several bugs. A **data race** loses updates or breaks an invariant. A **deadlock** happens when two threads each hold a lock the other one needs. You can avoid it with a global lock order, by acquiring locks with timeouts, or by holding at most one lock. Livelock, starvation and priority inversion are other traps. In a livelock, two threads keep reacting to each other without progress. Starvation is a thread that never gets its turn. Priority inversion is a low-priority task holding a lock a high-priority task needs.

Whatever the trap, the habits are the same. Keep critical sections tiny and free of I/O. Never call unknown callbacks while you hold a lock. Prefer queues and immutable messages over shared mutable data, and test with stress loops.

#### Producer/consumer with a bounded queue

Two roles appear in nearly every pipeline: a producer that creates work, and consumers that handle it. A bounded queue sits between them and stops a fast producer from flooding memory. When the queue is full, `put()` waits until the consumers catch up, and that waiting is the backpressure the code comment mentions. The sentinel object tells each consumer that no work is left.

```python
import queue, threading

q: queue.Queue = queue.Queue(maxsize=100)          # bounded: put() blocks when full = backpressure
SENTINEL = object()

def producer(items):
    for it in items:
        q.put(it)                                   # blocks if consumers are slower
    for _ in range(N_CONSUMERS):
        q.put(SENTINEL)

def consumer():
    while (item := q.get()) is not SENTINEL:
        try: handle(item)
        finally: q.task_done()
```

`task_done()` marks each item as finished, so `join()` can tell when all the work is complete.

#### `concurrent.futures`

Managing raw `Thread` objects gets tiring fast. `concurrent.futures` is the high-level API for pools: you submit callables and get `Future` objects back. A future is a stand-in for a result that is not ready yet.

```python
from concurrent.futures import ThreadPoolExecutor, as_completed, wait, FIRST_EXCEPTION
import requests

def check(host):
    r = requests.get(f"https://{host}/healthz", timeout=5)
    return host, r.status_code

hosts = [...]
results, errors = {}, {}
with ThreadPoolExecutor(max_workers=50, thread_name_prefix="probe") as pool:
    futs = {pool.submit(check, h): h for h in hosts}
    for fut in as_completed(futs, timeout=120):                 # yields as each completes; overall deadline
        h = futs[fut]
        try:
            results[h] = fut.result()[1]                          # re-raises the worker's exception here
        except Exception as exc:
            errors[h] = repr(exc)
print(len(results), "ok;", len(errors), "failed")
```

`as_completed` yields each future as soon as it finishes, so one slow host does not hold up the report. The `try` block around `fut.result()` re-raises the worker's exception at that point, where you can record it.

`pool.map(fn, iterable, timeout=..)` returns a generator. It yields results in the exact order of the input `iterable`, and it raises the first exception when that item is reached. The order matters. Suppose you check 20 hosts and the second one is slow. With `pool.map`, the results for hosts 3 to 20 sit finished but unreported until host 2 returns, so a progress display appears to freeze even though the workers are busy.

When you want each result as soon as its task finishes, combine `executor.submit` with `futures.as_completed`. Keep a dictionary that maps every submitted `Future` back to its input, as `futs` does in the example above. The loop then runs `for fut in as_completed(futs):`, can report live progress, and ties each exception to the host that caused it. The function `run_threadpool_to_do_map()` in `code/part03/python_concurrency_models.py` models this pattern.

A `Future` gives you `Future.result(timeout)`, `.exception()`, `.add_done_callback()` and `.done()`, plus `.cancel()`, which works only if the task has not started. Leaving the `with` block waits for all pending work, through `shutdown(wait=True)`. If an exception occurs, `shutdown(wait=False, cancel_futures=True)`, available from 3.9, drops the queued tasks. Executors do not interrupt running tasks when a timeout expires, so set timeouts on the I/O inside each task.

#### Backpressure with executors (avoiding the "10 million futures" OOM)

Here is a failure you will meet on real jobs: a script lists 10 million S3 keys, submits one future per key, and runs out of memory before the first result arrives. A loop that calls `pool.submit(...)` for every item in a huge iterable creates all the futures at once and holds them. Memory grows before any work has started. The helper below feeds the pool in a bounded way instead.

```python
from itertools import islice
from concurrent.futures import ThreadPoolExecutor, wait, FIRST_COMPLETED

def bounded_map(fn, iterable, *, workers=50, max_inflight=200):
    it = iter(iterable)
    with ThreadPoolExecutor(max_workers=workers) as pool:
        inflight = {pool.submit(fn, x) for x in islice(it, max_inflight)}
        while inflight:
            done, inflight = wait(inflight, return_when=FIRST_COMPLETED)
            for fut in done:
                yield fut.result()                            # or handle errors here
            for x in islice(it, len(done)):                    # refill to keep max_inflight outstanding
                inflight.add(pool.submit(fn, x))
```

The helper keeps at most `max_inflight` futures alive. Each time some of them finish, it yields their results and submits the same number of new items. Memory therefore stays at `O(max_inflight)`, however large the input is. This is a classic production fix for S3 listing and copy jobs and for fleet-wide commands.

#### Thread safety of common objects

Some objects are safe to share between threads, and some are not. `queue.Queue`, `logging`, single `list.append` and `pop` calls, and single `dict` operations are safe. Compound operations are not. Never assume a client object is safe to share between threads.

The clients you use every day deserve a check before you share them. Among common clients, only the low-level `boto3` client is documented as thread-safe, while `boto3` sessions and resources are not. A `requests.Session` is mostly safe for simple use, but its documentation makes no strong guarantee. A single paramiko `SSHClient` is not designed for concurrent use from several threads, so open one connection per worker.

Database drivers differ, and they say how. The DB-API `threadsafety` attribute of the driver module tells you whether threads may share the module, a connection or neither. By default, `sqlite3` refuses to use a connection from another thread. When in doubt, create one client per thread with `threading.local()`.

### 3. Processes

The colleague with the slow number-crunching script needs a different answer. While the GIL stands, threads cannot give pure-Python CPU work more than one core. Processes get around the GIL, because each one runs its own interpreter with its own lock. The example below hashes large files in a pool of worker processes, so the hashing can use several cores at once.

#### `multiprocessing` and `ProcessPoolExecutor`

```python
from concurrent.futures import ProcessPoolExecutor
import os, hashlib

def sha(path):                       # must be a top-level function: arguments and results are pickled
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""): h.update(chunk)
    return path, h.hexdigest()

if __name__ == "__main__":           # REQUIRED with spawn and forkserver (the default on macOS and Windows, and on Linux from 3.14): guards re-import
    files = [...]
    with ProcessPoolExecutor(max_workers=os.cpu_count()) as pool:
        for path, digest in pool.map(sha, files, chunksize=16):          # chunksize batches IPC for many small tasks
            print(digest, path)
```

Each process starts in one of three ways. `fork` copies the parent quickly: the child shares the parent's memory pages, and copy-on-write means a page is physically copied only when one side writes to it. But `fork` is unsafe with threads, with locks held at fork time, with CUDA contexts and with open sockets. It was the default on Linux up to Python 3.13.

`spawn` starts a fresh interpreter that imports your module. It is safe but slower, and it needs picklable arguments and the `if __name__ == "__main__"` guard. `forkserver` has a clean server process fork the workers, and it became the default on Linux, and other POSIX systems except macOS, in Python 3.14. macOS and Windows default to `spawn`. Select a method with `multiprocessing.set_start_method("spawn")` or `mp_context=multiprocessing.get_context("forkserver")`.

One rule deserves its own warning line. **Never use `fork` after initialising CUDA.** That is why PyTorch DataLoader workers and distributed launchers use `spawn` or `forkserver`. Avoid forking a process that has running threads or gRPC or OpenMP state, too.

Arguments and return values cross process boundaries through pickle, Python's way of turning objects into bytes so another process can rebuild them. Lambdas, nested functions, open files, sockets and locks cannot be pickled, so use top-level functions and plain data. Large objects get copied, which is slow. Pass file paths or indices instead, or use shared memory.

Several tools share data between processes: `multiprocessing.Queue/Pipe/Manager`, `Value` and `Array` (ctypes, with locks), and `multiprocessing.shared_memory.SharedMemory`. `SharedMemory` gives you zero-copy buffers, and it is the basis for NumPy arrays shared across processes. Memory-mapped files work too, through `numpy.memmap`. Under `fork`, read-only data is shared copy-on-write. Reference-count writes can trigger page copies, and `gc.freeze()` helps.

`multiprocessing.Pool(processes)` offers `map`, `imap_unordered`, `apply_async` and `starmap`. Set `maxtasksperchild` to recycle leaky workers. Use `initializer` to set up per-worker state, such as opening a model or a database connection.

Each process takes tens of milliseconds to start, plus the time for its imports. Serialising data between processes adds cost, and memory gets duplicated. Use chunking, long-lived workers and coarse-grained tasks to keep those costs small.

An exception in a worker re-raises in the parent, with its traceback text attached. If the kernel's out-of-memory killer stops a worker, you get `BrokenProcessPool`, which you must handle and recover from. Set resource limits as well.

Under `fork`, children inherit signal handlers. Handle `SIGTERM` in the parent and call `pool.terminate()` to stop the children. If the parent is killed with `SIGKILL`, the workers can be orphaned. To clean them up, use `prctl(PR_SET_PDEATHSIG)` or a supervisor such as systemd or Kubernetes. Use `daemon=True` with care.

`os.cpu_count()` reports the host's CPUs, not the container's CPU limit. Use `len(os.sched_getaffinity(0))`, or read the cgroup `cpu.max` file. If you oversubscribe a CPU-limited container, the kernel throttles it, and the throttling shows up in `cpu.stat`.

Size your pools to the cores your container really gets, and keep the tasks coarse so the overhead stays small.

#### GPUs and data loading

PyTorch's `DataLoader(num_workers=N)` uses worker processes to decode and augment data. Tune `num_workers`, `prefetch_factor`, `pin_memory` and `persistent_workers`. Avoid forking after CUDA is initialised, and watch for memory duplication. Training launchers such as `torchrun`, accelerate, DeepSpeed, `mpirun` and Slurm `srun` give each GPU its own process. Concurrency here means one process per GPU, with NCCL handling communication, as Part 14 covers. Threads inside a rank, meaning one process of the distributed job, are for I/O, such as prefetching, not for compute. Keep one process per GPU, and let threads handle only the I/O.

### 4. asyncio

#### Why asyncio

Now scale the fan-out up to the 5,000-BMC poll from the exercises. Threads are heavy. Each one has its own stack and is scheduled by the kernel, so you can run only thousands of them. asyncio takes another route. It runs many tasks cooperatively on one thread, using an event loop and non-blocking I/O through epoll or kqueue. An event loop is a scheduler that lives on a single thread and switches between tasks at their `await` points. A task runs until it hits an `await` on something that is not ready. Then it yields control, so tens of thousands of concurrent connections cost very little. The price is that all code on the loop must be non-blocking, libraries must be async-aware, and any CPU-bound or blocking call stalls every task.

#### Core concepts

Here is the shape of a real async fan-out. The example below fetches many health endpoints through a semaphore, so no more than 100 requests run at once.

```python
import asyncio
import aiohttp

async def fetch(session, host):                   # coroutine function: calling it returns a coroutine object (does not run yet)
    timeout = aiohttp.ClientTimeout(total=5)       # aiohttp wants a ClientTimeout object, not a bare number
    async with session.get(f"https://{host}/healthz", timeout=timeout) as r:
        return host, r.status

async def main(hosts):
    sem = asyncio.Semaphore(100)                  # bounded concurrency
    async with aiohttp.ClientSession() as session:
        async def bounded(h):
            async with sem:
                try:
                    return await asyncio.wait_for(fetch(session, h), timeout=10)
                except Exception as exc:
                    return h, repr(exc)
        return await asyncio.gather(*(bounded(h) for h in hosts))
results = asyncio.run(main(hosts))                # creates the loop, runs main, closes the loop
```

A coroutine is an `async def` function. Calling it returns a coroutine object without running it. `await` suspends the caller until the awaited coroutine, future or task completes. You can use `await` only inside an `async def` function.

`asyncio.create_task(coro)` schedules a coroutine to run concurrently. Keep a reference to the task. The loop holds only weak references, so a task you drop can be garbage collected mid-flight. Tasks can be awaited, cancelled and inspected.

The event loop is a single-threaded scheduler. `asyncio.run()` is the entry point. Avoid `get_event_loop()` outside a running context.

`gather(*aws, return_exceptions=True)` runs awaitables concurrently and collects their results. With `return_exceptions=False`, the first exception propagates, but the others keep running. `TaskGroup`, added in 3.11, gives you structured concurrency. Tasks started in the group are awaited on exit. If one fails, the others are cancelled and an `ExceptionGroup` is raised.

```python
async def poll_all(nodes):
    results = {}
    try:
        async with asyncio.TaskGroup() as tg:                  # structured concurrency
            for n in nodes:
                tg.create_task(poll(n, results))
    except* TimeoutError as eg:
        log.error("timeouts: %s", [str(e) for e in eg.exceptions])
    return results
```

In `poll_all`, the `except*` clause handles the `TimeoutError` exceptions that the group collects. Then the function returns `results`.

Use `await asyncio.wait_for(coro, timeout)` or the `async with asyncio.timeout(10):` block, available from 3.11. Every network await needs a timeout. Without one, you get a silent hang, where a half-open connection waits forever.

`task.cancel()` raises `asyncio.CancelledError` at the task's current `await`. Clean up in a `finally` block and re-raise `CancelledError`. Never swallow it. Use `asyncio.shield()` to protect critical sections. Timeouts and `TaskGroup` both rely on cancellation.

`asyncio.Lock`, `Semaphore`, `Event`, `Condition` and `Queue` are the async versions of the thread primitives. A bounded `Queue`, created with `maxsize`, gives you backpressure, because `await q.put()` waits while the queue is full. These primitives are not thread-safe across threads. An `asyncio.Semaphore(100)` throttles active HTTP requests, as the earlier example does. Wrap each request in `async with semaphore:`, and use `asyncio.as_completed` to handle results as they arrive.

An asynchronous iterable implements `__aiter__`, which returns an asynchronous iterator. That iterator defines `async def __anext__`, which raises `StopAsyncIteration` when it runs out. `async with` enters and exits through `__aenter__/__aexit__`, or the `contextlib.asynccontextmanager` decorator builds that pair for you.

An asynchronous generator combines `async def` with `yield`. A useful case is a probe that checks many hosts and yields each result as it completes: it starts one coroutine per host, loops over `asyncio.as_completed`, awaits each finished one, and yields its result.

PEP 530 lets you use `async for` and `await` directly inside comprehensions and generator expressions. Examples include `[x ** 2 async for x in AsyncRange(1, 5)]`, `{name: found async for name, found in multi_probe(names)}`, and `{name for name in names if (await probe(name)).found}`. Note that `async for` awaits each item in turn, as the iterator yields it. To run a batch of coroutines concurrently, use `await asyncio.gather(*coros)` or `asyncio.TaskGroup`.

Standard Python has no portable non-blocking file writes, so wrap a blocking save in `await asyncio.to_thread(save, data, path)` and the event loop never stalls on disk. Async database drivers and stream writers split their work into explicit `await` stages, for example `writer.write(data); await writer.drain()`.

`asyncio.create_subprocess_exec(*cmd, stdout=PIPE)`, followed by `await proc.communicate()`, runs a command without blocking. Because `communicate` reads both streams, it avoids pipe deadlocks.

Use `await asyncio.to_thread(blocking_fn, args)`, available from 3.9, or `loop.run_in_executor(executor, fn, *args)`, to run blocking or CPU-heavy code off the loop. For CPU-bound work, pass a `ProcessPoolExecutor` to `run_in_executor`.

Common async libraries include aiohttp, httpx, asyncssh, aiofiles, which uses threads under the hood, asyncpg, aioredis/redis.asyncio, aiokafka, `kubernetes_asyncio`, aioboto3, aiobotocore and grpc.aio. Sync libraries such as requests, paramiko and boto3 block the loop when they run inside coroutines, so wrap them with `to_thread`.

Run `asyncio.run(main(), debug=True)`, or set `PYTHONASYNCIODEBUG=1`, to switch on debug mode. It logs callbacks that run longer than 100 ms, coroutines that were never awaited, and tasks destroyed while still pending. Use `loop.slow_callback_duration` for the slow-callback threshold. Use `asyncio.all_tasks()` and `task.print_stack()` to see where tasks are stuck. When the loop itself is blocked, `py-spy dump --pid` shows the stacks.

`uvloop` is a faster drop-in event loop for Linux and macOS, and it improves throughput for servers. Behaviour differs between platforms, with selector and proactor loops as one example. Production Linux is the norm.

#### A worker-pool template

You now have every piece, so here is the loop you will actually ship. This template ties the earlier pieces together: a bounded queue, a fixed set of workers, per-item timeouts, and clean shutdown on signals.

```python
import asyncio, logging, random, signal
log = logging.getLogger("pool")

async def worker(name, q: asyncio.Queue, results: list, handler):
    while True:
        item = await q.get()
        try:
            results.append(await asyncio.wait_for(handler(item), timeout=30))
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            log.warning("%s failed on %r: %r", name, item, exc)
            results.append(exc)
        finally:
            q.task_done()

async def run_pool(items, handler, concurrency=50, queue_size=500):
    q: asyncio.Queue = asyncio.Queue(maxsize=queue_size)       # bounded: producer awaits when workers lag
    results: list = []
    workers = [asyncio.create_task(worker(f"w{i}", q, results, handler)) for i in range(concurrency)]
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, stop.set)
    try:
        for it in items:                                        # works with a (sync) generator of any length
            if stop.is_set(): break
            await q.put(it)
        await q.join()                                          # wait until all queued items are processed
    finally:
        for w in workers: w.cancel()
        await asyncio.gather(*workers, return_exceptions=True)
    return results
```

The template has bounded memory, bounded concurrency, per-item timeouts and error isolation, and clean cancellation on signals. Tune `concurrency` and `queue_size` to what your targets can take, and you have a fleet loop you can trust.

### 5. Patterns for infrastructure fan-out

#### Retries, backoff and jitter

Targets fail, and a fleet tool that cannot fail gracefully is not finished. Retry only idempotent operations and transient errors, such as timeouts, connection resets, 429 or 503 responses. Idempotent means safe to repeat: doing it twice leaves the same result as doing it once. Use exponential backoff with **full jitter**, so that retries from many clients do not synchronise into a storm. Cap the total time, honour `Retry-After`, and log each attempt.

```python
import asyncio, random

async def retry(fn, *, attempts=5, base=0.5, cap=20.0, retry_on=(asyncio.TimeoutError, ConnectionError)):
    for i in range(attempts):
        try:
            return await fn()
        except retry_on as exc:
            if i == attempts - 1: raise
            delay = random.uniform(0, min(cap, base * 2 ** i))            # full jitter
            await asyncio.sleep(delay)
```

On each failed attempt, the `retry` helper waits a random delay between zero and the smaller of `cap` and `base * 2 ** i`. On the last attempt it re-raises the error instead.

Libraries such as `tenacity` and `backoff` implement this for you. HTTP clients also have retry adapters, for example `urllib3.util.Retry` with `requests.adapters.HTTPAdapter`.

#### Rate limiting and circuit breaking

Protect the targets, and protect yourself. A token bucket, from `aiolimiter` or from an asyncio semaphore plus a sleep, limits the rate. Per-host concurrency limits, with one semaphore per host, rack or BMC network, keep any single target from being overloaded. A circuit breaker stops calling a failing dependency for a cool-down period, which gives it time to recover. Handle `Retry-After` too, and consider adaptive concurrency, such as AIMD, the approach TCP uses. For BMC and Redfish fleets, limit concurrency per rack, so the management switches are not overwhelmed.

#### Aggregating results

A fleet run should end with a report, not with a crash. Return a `Result(host, ok, value|error, duration)` for each item. Summarise at the end with the success and failure counts, the slowest items and the error classes. Exit non-zero if a critical failure occurred, and keep the raw errors for diagnosis. Do not let one exception abort everything unless you mean it to. Use `return_exceptions=True`, or catch errors inside the worker.

#### Streaming and pagination

Big listings arrive one page at a time, and pipelines let you work on each page as it arrives. Combine async generators with queues to build pipelines. A producer loops with `async for page in client.list_pages(): await q.put(page)`. Consumers process the pages in parallel, under bounded concurrency. Memory stays flat, because the queue's bound limits how many pages wait at once.

#### Scheduling and periodic tasks

Many agents need to run on a schedule, and a naive sleep is where the drift starts. A simple periodic loop looks like `while not stop.is_set(): await run_once(); await asyncio.wait_for(stop.wait(), timeout=interval)`. The wait is interruptible, so a stop signal ends the loop without waiting out the full interval. Use `time.monotonic()` for intervals that do not drift. For cron-style schedules, prefer systemd timers, Kubernetes CronJobs or APScheduler. Compute the next deadline rather than sleeping a fixed amount, so the drift does not build up.

#### Combining models

The three models are not rivals, and real services combine them.

Mix asyncio with processes using `await loop.run_in_executor(process_pool, cpu_fn, data)`. Mix threads with asyncio by submitting coroutines from a thread with `asyncio.run_coroutine_threadsafe(coro, loop)`, and by touching the loop with `loop.call_soon_threadsafe`.

Multiprocess web servers, such as gunicorn or uvicorn workers, give each process its own event loop, so they scale across cores. Share state through external stores such as Redis, not through memory.

FastAPI `BackgroundTasks` suit short fire-and-forget work. For durable work, use real queues, which chapter 3.7 covers.

#### Distributed concurrency

When one machine is not enough, you move to Slurm job arrays and `srun`, Kubernetes Jobs with `completions`, `parallelism` and indexed jobs, Ray remote functions and actors, Dask, or Celery and RQ workers. At that scale, idempotency, checkpointing and at-least-once semantics, meaning a task may run more than once but must never be silently lost, matter more than the in-process model. Design for those three first, before you choose the framework.

### 6. Pitfalls and diagnosis

It is late, the fleet loop has gone quiet, and the logs say nothing. Concurrency bugs almost always show up as a symptom first. Start from the symptom you see, then read across the row to its likely cause and remedy. If your service hangs, for instance, begin with the rows about timeouts and blocked loops.

| Problem | Symptom | Cause / remedy |
|---|---|---|
| Blocking the event loop | Tasks stall, timeouts everywhere, loop "slow callback" warnings | Sync I/O (`requests`, `time.sleep`, `subprocess.run`, heavy CPU) in a coroutine: use async APIs or `to_thread` |
| Un-awaited coroutine | Work never happens; "was never awaited" warning | Forgot `await`/`create_task` |
| Dropped task reference | Tasks vanish or exceptions never seen ("Task exception was never retrieved") | Keep references; await or add done callbacks |
| Swallowed `CancelledError` | Cannot cancel/shutdown | Re-raise it; don't use bare `except` |
| Missing timeouts | Hangs after network blips | `wait_for`/`timeout` on every await; socket timeouts; `timeout=` in clients |
| Unbounded fan-out | OOM, too many open files, target overload | Semaphores, bounded queues, `islice` feeding |
| Thread-unsafe shared state | Rare wrong results | Locks, queues, thread-local, immutable data |
| Deadlock | Everything idle forever | Lock ordering, timeouts, avoid nested locks; `faulthandler.dump_traceback_later(60)`; `py-spy dump` |
| Fork with threads/CUDA/locks | Hangs in children, CUDA errors | Use `spawn`/`forkserver`; fork early before threads |
| Pickle errors | `Can't pickle local object` | Top-level functions; data classes; avoid lambdas |
| Worker leaks | Memory growth in pools | `maxtasksperchild`, recycle, fix leaks, `tracemalloc` |
| Zombie/orphaned processes | Defunct processes, leftover workers | `wait()`, context managers, process groups, supervisors |
| Oversubscription | CPU throttling, slow runs | Match workers to cgroup limits; avoid nested parallelism (NumPy threads x process pool: set `OMP_NUM_THREADS=1`) |
| Thundering herd / retry storm | Target collapse | Jittered backoff, limits, circuit breakers |
| Lost exceptions in threads | Silent partial results | Use futures; `threading.excepthook` |
| `signal` in non-main thread | `ValueError: signal only works in main thread` | Install handlers in the main thread / `loop.add_signal_handler` |
| `asyncio.run()` inside a running loop | `RuntimeError` (Jupyter, frameworks) | `await` instead; `nest_asyncio` only for notebooks |

Most of these rows come down to two habits: put a timeout on every wait, and bound every queue and pool.

Several tools help you find the cause. Use `faulthandler.enable()` and `faulthandler.dump_traceback_later(timeout, repeat=True)`, or `kill -SIGUSR1` with `faulthandler.register`. `py-spy dump`, `py-spy top` and `py-spy record` sample a process without any code changes. Then there are `threading.enumerate()`, `sys._current_frames()`, `asyncio.all_tasks()`, `psutil.Process().num_threads()`, `ss -s`, `lsof -p`, `strace -f -p`, `perf` and `tracemalloc`. Track metrics for in-flight tasks, queue depth and latency percentiles as well.

### 8. Common mistakes

Most of these mistakes come from picking the wrong tool for the job. Threads for CPU-bound pure Python is the classic. asyncio with blocking libraries that never get offloaded is another. Treating async as faster by default is a third, and for a handful of requests the overhead is not worth it.

Unbounded work is the next trap. Concurrency with no semaphore, queue or pool limit, unbounded queues and millions of futures all exhaust memory and sockets.

Error handling fails quietly. Missing timeouts, swallowed `CancelledError`, and fire-and-forget tasks without references cause silent failures. Forgetting to collect worker exceptions, or aborting a fleet operation on the first failure, hides the failures that matter.

Shared state is risky. Sharing mutable state across threads or processes, instead of passing messages, invites races. So does assuming the GIL makes code thread-safe.

Process setup breaks quietly too. Forking after threads or CUDA initialisation, forgetting `if __name__ == "__main__"` with spawn, and passing unpicklable objects all cause failures.

Retries need care. Retrying non-idempotent operations, or retrying without jitter and caps, can make an outage worse.

Pool sizing is easy to get wrong. Sizing pools by `cpu_count()` inside containers, or nesting a process pool over BLAS threads, oversubscribes the cores. Check that every pool and queue has a limit, and every await has a timeout, before you ship.

### 9. Interview angles

Interviewers love this material, and each question below tests a different part of the chapter. Answer it aloud before you check your reasoning against the sections above.

- "Explain the GIL. When do threads help? When do you need processes?"
- "How would you query 10,000 servers concurrently and safely?"
- "Threads vs asyncio: trade-offs; how do they handle blocking calls?"
- "What's `asyncio.gather` vs `TaskGroup`? How does cancellation work?"
- "What is backpressure and how do you implement it in Python?"
- "A service's async handlers hang after a network blip. What do you check? Start with timeouts, a blocked loop and dropped tasks."
- "Why does fork after CUDA initialisation fail? How do DataLoader workers avoid it?"
- "How do you shut down a multi-threaded/async worker gracefully on SIGTERM?"
- "How would you parallelise processing of a 5 TB dataset? Think about shards, processes or Ray, Dask and Slurm arrays, I/O and checkpointing."

### Checkpoint questions (20)

<details>
<summary>1. Distinguish Concurrency from Parallelism and I/O-bound from CPU-bound workloads.</summary>

- **Concurrency** means a program juggles several tasks so they overlap in time. For example, one core can interleave them, and that still counts. It is "dealing with lots of things at once". **Parallelism** means running several computations at the same moment on multiple physical CPU cores or GPUs. It is "doing lots of things at once".
- **I/O-bound** work mostly waits on network sockets, disks or subprocesses, and concurrency with `asyncio` or threads overlaps those waits. **CPU-bound** work spends its time executing instructions, so it needs multi-process parallelism, or native C, Rust or CUDA code, to go faster.
</details>

<details>
<summary>2. What is the CPython GIL, when is it released, and why doesn't it make `counter += 1` thread-safe?</summary>

The **Global Interpreter Lock (`GIL`)** is a mutex in CPython. It lets only one thread per process run Python bytecode at a time, and it protects CPython's reference counting and C extension state.
- **When released:** The GIL is released during blocking OS I/O, such as `socket` calls, file reads and writes, `time.sleep` and `subprocess`. Many C extensions release it during heavy native work, including NumPy, PyTorch, `hashlib`, `zlib` and `bz2`.
- **Why `counter += 1` still races:** CPython switches threads every `5 ms` (`sys.getswitchinterval()`). The statement `counter += 1` compiles into several bytecode steps, `LOAD_GLOBAL`, `BINARY_OP` and `STORE_GLOBAL`, so a switch between the load and the store loses an update. Only a `with threading.Lock():` block prevents that. Python 3.13 and later offer experimental free-threaded builds under PEP 703, and subinterpreters use PEP 684.
</details>

<details>
<summary>3. A status spinner runs in a thread, a process or an asyncio task while the main work switches from a 3-second sleep to a long CPU-bound computation. What happens to each spinner?</summary>

- **Spinner in a thread:** Keeps spinning. The computation is pure-Python CPU work, but CPython pauses it every 5 ms (`sys.getswitchinterval()`). That gives the spinner thread time to wake, print one character and release the GIL again.
- **Spinner in a process:** Keeps spinning in true parallelism, because the child process has its own interpreter and its own GIL, on another core.
- **Spinner in an asyncio task:** Freezes completely. The event loop is single-threaded and cooperative, with no time slicing. The computation has no `await`, so it holds the thread until it finishes, starving the spinner the whole time.
</details>

<details>
<summary>4. How do you stop a Python `Thread` versus an `asyncio.Task`, and what does `daemon=True` mean?</summary>

- **Stopping a `Thread`:** You cannot kill or interrupt a Python thread from outside. Use cooperative cancellation instead. Pass a **`threading.Event`** (`done`), and have the worker check it in its loop, as in `while not done.wait(timeout):`. Keep all blocking I/O time-bounded, so the thread can exit and be joined with `t.join(timeout=10)`.
- **Stopping an `asyncio.Task`:** `task.cancel()` schedules an **`asyncio.CancelledError`** at the coroutine's suspended `await`. The coroutine runs its `finally:` cleanup, and it must re-raise `CancelledError`.
- **`daemon=True`:** A daemon thread stops abruptly when the main thread exits. It skips `finally:` blocks and does not flush files. Non-daemon threads keep the process alive until they finish.
</details>

<details>
<summary>5. Compare `Lock`, `RLock`, `Event`, `Condition`, `Semaphore`, and `queue.Queue(maxsize=N)`.</summary>

- **`Lock`** is a basic mutex. Acquiring it twice in the same thread deadlocks.
- **`RLock`** is re-entrant. The same thread can acquire it several times, but it must release it the same number of times.
- **`Event`** is a thread-safe boolean flag, with `set()`, `clear()` and `wait(timeout)`, used for start and shutdown signals.
- **`Condition`** pairs a lock with a wait set. It offers `wait_for(predicate)`, `notify()` and `notify_all()` for state changes.
- **`Semaphore(N)` and `BoundedSemaphore(N)`** cap concurrent access at `N` threads.
- **`queue.Queue(maxsize=N)`** is a thread-safe FIFO queue. `put()` blocks once `maxsize` is reached, which gives fast producers automatic **backpressure**. `task_done()` and `join()` track completion, and a `SENTINEL = object()` poison pill tells workers to exit.
</details>

<details>
<summary>6. Contrast `executor.map()` with `executor.submit()` + `as_completed(to_do_map)` in `concurrent.futures`.</summary>

- **`executor.map(fn, iterable)`** yields results strictly in the order of `iterable`. If the second of 20 tasks takes 11 seconds while the other 18 take microseconds, `executor.map` waits for item 2 before it yields items 3 to 20. It also raises the first exception it meets during iteration.
- **`executor.submit(fn, x)` + `as_completed(to_do_map)`** yields futures in completion order, through `for fut in as_completed(to_do_map):`. The dictionary `to_do_map = {executor.submit(fn, h): h for h in hosts}` maps each future back to its input. That allows immediate progress reporting and per-host error isolation, through `try: res = fut.result() except Exception as exc: errors[to_do_map[fut]] = exc`.
</details>

<details>
<summary>7. Why does `[pool.submit(fn, x) for x in ten_million_items]` cause an Out-Of-Memory crash, and how does `bounded_map` fix it?</summary>

Submitting every item up front creates 10 million `Future` objects, their closure arguments and their internal work-queue entries in RAM, before the workers can drain them. That can consume gigabytes. `bounded_map` seeds the pool with at most `max_inflight` futures, using `islice(it, max_inflight)`. It then waits for at least one to finish, with `done, inflight = wait(inflight, return_when=FIRST_COMPLETED)`, yields those results, and submits only `len(done)` replacements from `islice(it, len(done))`. Memory stays at **`O(max_inflight)`**.
</details>

<details>
<summary>8. Compare the three `multiprocessing` start methods (`fork`, `spawn`, `forkserver`), and explain why you must never `fork` after initializing CUDA or threads.</summary>

- **`fork`** clones the parent with copy-on-write. It is fast, but only the calling thread is duplicated. If another thread held a mutex, such as a Python lock, glibc `malloc`, gRPC, OpenMP or the **CUDA driver runtime**, that lock stays locked forever in the child. The result is a deadlock or a `CUDA_ERROR_NOT_INITIALIZED` crash.
- **`spawn`** starts a fresh interpreter and re-imports the main module. It is required on macOS and Windows, and it is the default only on macOS and Windows, since Python 3.14 made `forkserver` the Linux default. It needs **`if __name__ == "__main__":`** and picklable top-level functions and arguments.
- **`forkserver`** forks workers from a clean, single-threaded server process. It is the default on Linux from Python 3.14. That server starts before CUDA or threads are initialised.
</details>

<details>
<summary>9. How do you share large numeric arrays across worker processes without pickling overhead or copy-on-write page faults?</summary>

1. Use **`multiprocessing.shared_memory.SharedMemory`**, or `numpy.memmap`. Both give you an OS shared-memory buffer that processes attach to by name, with no serialisation or copying.
2. Call **`gc.freeze()` before forking** when the data is read-only, under `forkserver` or `fork`. It moves all currently allocated Python objects into the permanent GC generation. Reference-count and GC header writes during reads then do not dirty copy-on-write pages.
3. Pass **`chunksize=16`**, or higher, to `ProcessPoolExecutor.map` to batch IPC transfers across many small items. Use `maxtasksperchild` on `multiprocessing.Pool` to recycle leaky workers.
</details>

<details>
<summary>10. Why shouldn't you size a process pool with `os.cpu_count()` inside a Kubernetes pod or container?</summary>

For example, `os.cpu_count()` returns the logical CPUs of the physical host node, such as `128` on a dual-socket GPU server. It ignores the container's cgroup limit, such as `resources.limits.cpu: "4"`. Starting 128 workers inside a 4-CPU container causes heavy context-switch thrashing and CFS bandwidth throttling, which shows up as `nr_throttled` in `/sys/fs/cgroup/cpu.stat`. Use **`len(os.sched_getaffinity(0))`** or read the cgroup `cpu.max` file instead. When you use process pools, also set `OMP_NUM_THREADS=1` and `MKL_NUM_THREADS=1`, so that native BLAS libraries do not oversubscribe the cores.
</details>

<details>
<summary>11. How does the `asyncio` event loop achieve high concurrency on a single thread, and why must you hold a reference to `asyncio.create_task(coro)`?</summary>

The event loop multiplexes thousands of lightweight coroutine tasks on **one OS thread**. It uses non-blocking sockets and OS readiness notification, `epoll` on Linux or `kqueue` on macOS. Calling an `async def` function only returns a coroutine object. **`asyncio.create_task(coro)`** wraps that object in a `Task` and schedules it. The loop holds only **weak references** to tasks. So a fire-and-forget task whose result is not saved in a variable or a set can be garbage collected while it runs.
</details>

<details>
<summary>12. Compare `asyncio.gather(*aws, return_exceptions=...)`, `asyncio.as_completed(aws)`, and Python 3.11+ `asyncio.TaskGroup()`.</summary>

- **`asyncio.gather(*aws, return_exceptions=True)`** runs awaitables concurrently and returns results in input order. With `return_exceptions=True`, exceptions come back as values in the result list. With `return_exceptions=False`, the first exception reaches the caller at once, while the remaining tasks keep running in the background as orphans.
- **`asyncio.as_completed(aws)`**, yields each future or coroutine in completion order, as it finishes.
- **`async with asyncio.TaskGroup() as tg:`** gives you structured concurrency. Every task you add with `tg.create_task(...)` is awaited before the block exits. If one task raises an unhandled exception, the group cancels its sibling tasks, waits for their cleanup, and raises an `ExceptionGroup`, which you handle with `except*`.
</details>

<details>
<summary>13. How do `asyncio.wait_for(coro, timeout)` / `asyncio.timeout(10)` and `CancelledError` interact?</summary>

When the timeout expires in `await asyncio.wait_for(coro, timeout=10)` or `async with asyncio.timeout(10):`, `asyncio` calls **`task.cancel()`** on the inner task. It raises **`asyncio.CancelledError`** at the current `await`, waits for the `finally:` blocks to finish, and then raises `TimeoutError` to the caller. If your coroutine catches `except Exception:`, or uses a bare `except:` or `except BaseException:`, without re-raising `CancelledError`, you break timeouts and `TaskGroup` cancellation. In Python 3.8 and later, `CancelledError` inherits from `BaseException`, not `Exception`. Use `asyncio.shield(coro)` only when an operation must not be interrupted mid-flight.
</details>

<details>
<summary>14. Why do you wrap a blocking file write in `await asyncio.to_thread(save, data, path)`, and what happens if you call `time.sleep` or `requests.get` inside a coroutine?</summary>

Synchronous blocking calls, such as `time.sleep()`, `requests.get()`, `subprocess.run()` or a blocking disk write, freeze every other task on the single event-loop thread. Under `PYTHONASYNCIODEBUG=1`, they also trigger `Executing <Task ...> took 0.XXX seconds` warnings. Standard `asyncio` has no native file I/O API. So **`await asyncio.to_thread(save, data, path)`**, or `loop.run_in_executor(None, ...)`, sends the blocking function to asyncio's default `ThreadPoolExecutor`. That releases the GIL during disk and network I/O, and the loop keeps running while you await the result.
</details>

<details>
<summary>15. How do Asynchronous Iterators (`__aiter__`/`__anext__`), Asynchronous Generators (`async def` + `yield`), and PEP 530 Asynchronous Comprehensions work?</summary>

- **Async iterator (`AsyncRange`):** `__aiter__(self)` returns the iterator. `async def __anext__(self)` awaits any I/O, then returns the next item, or raises **`StopAsyncIteration`** when none remain.
- **Async generator (`multi_probe`):** Any `async def` function that contains `yield` returns an `AsyncGenerator`. You consume it with **`async for item in aiter:`**.
- **PEP 530 async comprehensions:** `[x async for x in aiter if cond]` and `{k: v async for k, v in multi_probe(names)}` consume async iterables. Inside an `async def` function, `[await probe(n) for n in names]` awaits coroutines in any comprehension.
</details>

<details>
<summary>16. How do you bound concurrency and memory in an `asyncio` service or fleet fan-out (`Semaphore` and bounded `asyncio.Queue` worker pool)?</summary>

1. **For a known list of targets:** Create `sem = asyncio.Semaphore(100)`, and wrap each request in `async with sem: return await fetch(h)`. That way, at most 100 sockets are open at once.
2. **For streaming or huge inputs, as in `run_pool`:** Create a bounded **`q = asyncio.Queue(maxsize=500)`**, and start a fixed number of worker tasks, here `concurrency=50`. Each worker loops on `item = await q.get()` inside a `try:` block, with `finally: q.task_done()`. When the workers fall behind, `await q.put(item)` suspends the producer. That is backpressure, and it keeps memory flat at `O(queue_size + concurrency)`.
</details>

<details>
<summary>17. Why do synchronized retries cause a "Retry Storm" (Thundering Herd), and how does Exponential Backoff with Full Jitter prevent it?</summary>

If 1,000 clients hit a briefly overloaded API or BMC switch, and all retry at fixed intervals such as `1s`, `2s`, `4s` and `8s`, they all hit the recovering server in the same millisecond, wave after wave. **Exponential backoff with full jitter** computes `delay = random.uniform(0, min(cap, base * 2 ** attempt))`. That spreads retries across `[0, cap]`, which smooths the load while the failed targets recover. Per-host or per-rack semaphores and circuit breakers help as well.
</details>

<details>
<summary>18. How do you bridge Threads and Asyncio safely (`to_thread`, `run_in_executor`, `run_coroutine_threadsafe`)?</summary>

- **From an `asyncio` coroutine to a blocking thread or process:** Use **`await asyncio.to_thread(fn, *args)`** for blocking I/O, or **`await loop.run_in_executor(process_pool, cpu_fn, *args)`** for CPU-bound work.
- **From an outside OS thread into a running event loop:** `asyncio` objects such as `Loop`, `Task`, `Queue` and `Event` are not thread-safe. Never call `loop.create_task()` or `q.put_nowait()` directly from another thread. Instead, use **`fut = asyncio.run_coroutine_threadsafe(coro, loop)`**, which returns a thread-safe `concurrent.futures.Future`, or `loop.call_soon_threadsafe(callback, *args)`.
</details>

<details>
<summary>19. How do production Python web/API servers (`uvicorn`, `gunicorn`, FastAPI) combine processes, threads, and `asyncio`?</summary>

The GIL binds one Python process to one core for bytecode. Production ASGI deployments run one worker process per CPU core, such as `gunicorn -k uvicorn.workers.UvicornWorker -w N` or `uvicorn --workers N`, or several Kubernetes Pod replicas. Each process runs its own `asyncio` event loop, often accelerated by `uvloop`, that handles thousands of concurrent I/O connections. Blocking calls go to the process's local thread pool, through `to_thread` or FastAPI `def` endpoints. State is shared across workers through external stores such as `Redis` or `PostgreSQL`.
</details>

<details>
<summary>20. How do you diagnose a hung multi-threaded or `asyncio` Python process in production without restarting it?</summary>

1. **`py-spy dump --pid <PID>`** (or `py-spy top`) samples the live process from outside and prints the call stack of every thread, with no code changes.
2. **`faulthandler`**: enable it with `faulthandler.enable()` and `faulthandler.register(signal.SIGUSR1)` at startup. Then `kill -SIGUSR1 <PID>` dumps every thread's stack to `stderr`. You can also use `faulthandler.dump_traceback_later(60, repeat=True)`.
3. **`asyncio` debug mode:** Run with `PYTHONASYNCIODEBUG=1`, or with `asyncio.run(main(), debug=True)`. It logs callbacks that take longer than `100 ms`, un-awaited coroutines and pending tasks, which you can list with `asyncio.all_tasks()`.
</details>
