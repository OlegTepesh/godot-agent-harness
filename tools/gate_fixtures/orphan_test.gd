extends GdUnitTestSuite
## A test that passes but leaves a node outside the tree (an orphan) must turn the test step red:
## GdUnit only warns about it (exit 101), and the gate reads the log, not the exit code.


func test_leaks_node() -> void:
	var leaked: Node = Node.new()
	assert_object(leaked).is_not_null()
