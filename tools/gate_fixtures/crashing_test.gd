extends GdUnitTestSuite
## A test that crashes on a null call must be red, not skipped.


func test_crashes() -> void:
	var node: Node = null
	assert_str(node.get_name()).is_equal("never")
