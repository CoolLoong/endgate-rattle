def _sha256_matches(rctx, path, expected):
    res = rctx.execute(["sha256sum", str(path)])
    if res.return_code != 0:
        return False
    return res.stdout.strip().split(" ")[0] == expected

def _find_local_bin(rctx, root):
    candidates = [
        root.get_child(".tools").get_child("rattle-3237c1496").get_child("bin").get_child("rattle"),
    ]
    rattle_home = rctx.os.environ.get("RATTLE_HOME", "")
    if rattle_home:
        candidates.append(rctx.path(rattle_home).get_child("bin").get_child("rattle"))
    home = rctx.os.environ.get("HOME", "")
    if home:
        candidates.append(rctx.path(home).get_child(".rattle").get_child("bin").get_child("rattle"))
    for cand in candidates:
        if cand.exists and _sha256_matches(rctx, cand, rctx.attr.compiler_sha256):
            return cand
    return None

def _rattle_compiler_impl(rctx):
    root = rctx.path(Label("//bazel:rattle_compiler.bzl")).dirname.dirname
    local_bin = _find_local_bin(rctx, root)
    if local_bin != None:
        rctx.symlink(local_bin, "rattle_bin")
    else:
        rctx.download(
            url = rctx.attr.archive_url,
            output = "archive.tar.zst",
            sha256 = rctx.attr.archive_sha256,
        )
        res = rctx.execute([
            "sh",
            "-c",
            "zstd -dc archive.tar.zst | tar -xOf - \"$1\" > rattle_bin && chmod +x rattle_bin && rm -f archive.tar.zst",
            "_",
            rctx.attr.archive_member,
        ])
        if res.return_code != 0:
            fail("failed to extract rattle binary from prebuilt rattle archive: %s" % res.stderr)
        if not _sha256_matches(rctx, rctx.path("rattle_bin"), rctx.attr.compiler_sha256):
            fail("extracted rattle binary sha256 mismatch; expected %s" % rctx.attr.compiler_sha256)
    rctx.file(
        "defs.bzl",
        """def _exec_impl(ctx):
    out = ctx.actions.declare_file(ctx.label.name)
    ctx.actions.symlink(output = out, target_file = ctx.file.src, is_executable = True)
    return [DefaultInfo(executable = out, files = depset([out]))]

prebuilt_executable = rule(
    implementation = _exec_impl,
    attrs = {"src": attr.label(allow_single_file = True, mandatory = True)},
    executable = True,
)
""",
        executable = False,
    )
    rctx.file(
        "BUILD.bazel",
        """load(":defs.bzl", "prebuilt_executable")

prebuilt_executable(
    name = "rattle",
    src = "rattle_bin",
    visibility = ["//visibility:public"],
)
""",
        executable = False,
    )

rattle_compiler = repository_rule(
    implementation = _rattle_compiler_impl,
    attrs = {
        "archive_url": attr.string(mandatory = True),
        "archive_sha256": attr.string(mandatory = True),
        "archive_member": attr.string(default = "rattle"),
        "compiler_sha256": attr.string(mandatory = True),
    },
    environ = ["HOME", "RATTLE_HOME"],
)
