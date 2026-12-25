def _rattle_ds_impl(rctx):
    rctx.download_and_extract(
        url = rctx.attr.archive_url,
        sha256 = rctx.attr.archive_sha256,
        stripPrefix = rctx.attr.strip_prefix,
        output = "upstream",
    )
    rctx.symlink("upstream/src/timer_queue.rt", "src/timer_queue.rt")
    rctx.symlink("upstream/specs/TimerQueue.antt", "specs/TimerQueue.antt")
    rctx.symlink("upstream/proofs/TimerQueue.antt", "proofs/TimerQueue.antt")
    rctx.symlink("upstream/proofs/TimerQueueLaws.antt", "proofs/TimerQueueLaws.antt")
    rctx.file(
        "src/lib.rt",
        """#![targets("x86_64-linux")]
#![total]

pub mod timer_queue;
""",
        executable = False,
    )
    rctx.file(
        "specs/Lib.antt",
        """pub mod TimerQueue
""",
        executable = False,
    )
    rctx.file(
        "proofs/MultisetLaws.antt",
        """from Rattle.core.specs.Traits.Cmp use Equal, Greater, Less, Ordering
from RattleGenerated.Prelude use inl, inr, refl, ◌≡◌, ◌⊎◌

pub by_order : (r : Ordering) → (r ≡ Less) ⊎ ((r ≡ Equal) ⊎ (r ≡ Greater))
by_order Less = inl refl
by_order Equal = inr (inl refl)
by_order Greater = inr (inr refl)
""",
        executable = False,
    )
    rctx.file(
        "proofs/Lib.antt",
        """from RattleGenerated.Prelude use ThisTarget
mod proofs ⦃this_target : ThisTarget⦄ where

pub mod MultisetLaws
pub mod TimerQueue
pub mod TimerQueueLaws
pub from Rattle.core.specs.Lemmas.Auto use with_elements as default_tactic
""",
        executable = False,
    )
    rctx.file(
        "BUILD.bazel",
        """load("@rattle//bazel:rules.bzl", "rattle_library")

rattle_library(
    name = "rattle_ds",
    deps = ["@rattle//library/std"],
    visibility = ["//visibility:public"],
)
""",
        executable = False,
    )

rattle_ds_repo = repository_rule(
    implementation = _rattle_ds_impl,
    attrs = {
        "archive_url": attr.string(mandatory = True),
        "archive_sha256": attr.string(mandatory = True),
        "strip_prefix": attr.string(mandatory = True),
    },
)
