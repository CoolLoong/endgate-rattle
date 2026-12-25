load("@rattle//bazel:rules.bzl", _rattle_binary = "rattle_binary", _rattle_library = "rattle_library")

def _with_no_cache(tags):
    if "no-cache" in tags:
        return list(tags)
    return list(tags) + ["no-cache"]

def rattle_library(name, tags = [], **kwargs):
    _rattle_library(name = name, tags = _with_no_cache(tags), **kwargs)

def rattle_binary(name, tags = [], **kwargs):
    _rattle_binary(name = name, tags = _with_no_cache(tags), **kwargs)

def _rattle_bin_test_impl(ctx):
    exe = ctx.executable.binary
    script = ctx.actions.declare_file(ctx.label.name + ".sh")
    ctx.actions.write(
        script,
        '#!/bin/sh\nexec %s "$@"\n' % exe.short_path,
        is_executable = True,
    )
    return [DefaultInfo(
        executable = script,
        runfiles = ctx.runfiles(files = [exe] + ctx.files.data),
    )]

_rattle_bin_test = rule(
    implementation = _rattle_bin_test_impl,
    attrs = {
        "binary": attr.label(executable = True, cfg = "target", mandatory = True),
        "data": attr.label_list(allow_files = True),
    },
    test = True,
)

def endgate_test(name, deps = [], size = "small", timeout = None, tags = [], data = [], **kwargs):
    rattle_binary(
        name = name,
        proved = True,
        testonly = True,
        deps = deps + ["@rattle//library/std"],
        **kwargs
    )
    test_kwargs = {
        "size": size,
        "tags": _with_no_cache(tags),
        "data": data,
    }
    if timeout != None:
        test_kwargs["timeout"] = timeout
    _rattle_bin_test(
        name = name + "_test",
        binary = ":" + name,
        **test_kwargs
    )

def _endgate_wrapped_binary_impl(ctx):
    out = ctx.actions.declare_file(ctx.label.name)
    core = ctx.executable.core
    src = ctx.file.launcher
    ctx.actions.run_shell(
        inputs = [src, core],
        outputs = [out],
        mnemonic = "EndgateWrapBinary",
        progress_message = "Embedding %s into %s" % (core.short_path, out.short_path),
        execution_requirements = {"no-cache": "1"},
        use_default_shell_env = True,
        command = """
set -eu
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT
cp "$2" "$TMP/core.bin"
(cd "$TMP" && objcopy -I binary -O elf64-x86-64 -B i386:x86-64 \
  --redefine-sym _binary_core_bin_start=endgate_core_start \
  --redefine-sym _binary_core_bin_end=endgate_core_end \
  --redefine-sym _binary_core_bin_size=endgate_core_size \
  --rename-section .data=.rodata,alloc,load,readonly,data,contents \
  core.bin core.o)
cc -O2 -Wall -Wextra -Werror -std=gnu11 -Wl,-z,noexecstack -o "$3" "$1" "$TMP/core.o"
""",
        arguments = [src.path, core.path, out.path],
    )
    return [DefaultInfo(
        executable = out,
        files = depset([out]),
        runfiles = ctx.runfiles(files = [out]),
    )]

_endgate_wrapped_binary = rule(
    implementation = _endgate_wrapped_binary_impl,
    attrs = {
        "launcher": attr.label(allow_single_file = True, mandatory = True),
        "core": attr.label(executable = True, cfg = "target", mandatory = True),
    },
    executable = True,
)

def endgate_wrapped_binary(name, launcher, core, tags = [], **kwargs):
    _endgate_wrapped_binary(
        name = name,
        launcher = launcher,
        core = core,
        tags = _with_no_cache(tags),
        **kwargs
    )
