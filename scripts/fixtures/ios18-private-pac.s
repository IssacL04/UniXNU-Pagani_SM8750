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

// generate_jop_key requests one 64-bit identifier on each attempt.
.globl _read_random
_read_random:
	cmp	x1, #8
	b.ne	1f
	mov	x4, x0
	mov	x5, x30
	bl	_early_random
	str	x0, [x4]
	ret	x5
1:	brk	#0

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

.globl _fixture_sign_region, _fixture_auth_region
_fixture_sign_region:
	pacia	x0, x3
	pacda	x1, x3
	ret

_fixture_auth_region:
	autia	x0, x3
	autda	x1, x3
	ret
