// Inputs come from the host. Each simulated XNU early_random call consumes one word.
.data
.p2align 3
.globl _fixture_rng, _kernel_task
_fixture_rng: .quad 0
_kernel_task: .quad 0

.text
.p2align 2
.globl _early_random
_early_random:
	adrp	x1, _fixture_rng@page
	add	x1, x1, _fixture_rng@pageoff
	ldr	x2, [x1]
	ldr	x0, [x2], #8
	str	x2, [x1]
	ret

.globl _fixture_sign, _fixture_auth
_fixture_sign:
	pacib	x0, x3
	pacdb	x1, x3
	pacga	x2, x2, x3
	ret

_fixture_auth:
	autib	x0, x3
	autdb	x1, x3
	ret
